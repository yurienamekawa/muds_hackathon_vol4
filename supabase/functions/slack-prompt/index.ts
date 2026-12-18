// スマホ（Slack）から自己申告に答える：Slack に送る係（docs/slack.md）
//
// 各自の Mac が、自分の Supabase のログインで呼ぶ。Slack の鍵（ボットのトークン）はここ（Secrets）にだけ置き、Mac には置かない。
//
// 呼び方：POST /functions/v1/slack-prompt  本文 {"action": ...}
//   link   {"slack_user_id": "U..."}  Slack のつなぎ先を登録し、本人の DM に「つなぐ」リンクを送る
//   status                            つないであるか {"linked": true/false, "pending": true/false}
//   unlink                            つなぎ先を消す
//   ask    {"timeout_min": 10}        DM に「バーで答える」リンクを送る。{"key": ..., "expires_at": ...}
//   finish {"key", "result", "fatigue"}  締め切って、DM を「記録しました」などに書き換える
//                                     result：slack（スマホで答えた）/ pc（PC で答えた）/ skip（答えない）/ timeout
//
// Secrets（Supabase の Edge Functions → Secrets）
//   SLACK_BOT_TOKEN  xoxb- で始まる、チームの Slack アプリのトークン
//   BAR_URL          バーのページ（mobile/index.html を Netlify に置いた URL）
//   SUPABASE_URL・SUPABASE_ANON_KEY・SUPABASE_SERVICE_ROLE_KEY は Supabase が自動で入れる

import { createClient } from "jsr:@supabase/supabase-js@2";

const SLACK_BOT_TOKEN = Deno.env.get("SLACK_BOT_TOKEN") ?? "";
const BAR_URL = (Deno.env.get("BAR_URL") ?? "").split("#")[0];
const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const ANON_KEY = Deno.env.get("SUPABASE_ANON_KEY") ?? "";
const SERVICE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";

const MIN_ASK_INTERVAL_S = 60;     // 同じ人に、これより短い間隔では送らない（いたずらで連打されないように）
const MAX_TIMEOUT_MIN = 30;

const admin = createClient(SUPABASE_URL, SERVICE_KEY, { auth: { persistSession: false } });

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

async function slack(method: string, body: Record<string, unknown>): Promise<Record<string, any>> {
  const res = await fetch(`https://slack.com/api/${method}`, {
    method: "POST",
    headers: { "Content-Type": "application/json; charset=utf-8", Authorization: `Bearer ${SLACK_BOT_TOKEN}` },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!data.ok) throw new Error(`slack ${method}: ${data.error}`);
  return data;
}

function hm(iso: string): string {
  return new Date(iso).toLocaleTimeString("ja-JP", { timeZone: "Asia/Tokyo", hour: "2-digit", minute: "2-digit" });
}

function pageLink(params: Record<string, string>): string {
  // 値は # のあとに入れる（ページのサーバーには送られない）
  const frag = new URLSearchParams({ ...params, u: SUPABASE_URL, a: ANON_KEY });
  return `${BAR_URL}#${frag}`;
}

function section(text: string) {
  return { type: "section", text: { type: "mrkdwn", text } };
}

async function dm(slackUserId: string): Promise<string> {
  const res = await slack("conversations.open", { users: slackUserId });
  return res.channel.id;
}

Deno.serve(async (req) => {
  if (req.method !== "POST") return json({ error: "method" }, 405);
  if (!SLACK_BOT_TOKEN || !BAR_URL) return json({ error: "not_configured" }, 500);

  // 呼んだ人を、その人のログイン（JWT）で確かめる
  const authHeader = req.headers.get("Authorization") ?? "";
  const asUser = createClient(SUPABASE_URL, ANON_KEY, {
    global: { headers: { Authorization: authHeader } },
    auth: { persistSession: false },
  });
  const { data: { user } } = await asUser.auth.getUser(authHeader.replace(/^Bearer\s+/i, ""));
  if (!user) return json({ error: "unauthorized" }, 401);
  const uid = user.id;

  let body: Record<string, any>;
  try {
    body = await req.json();
  } catch {
    return json({ error: "bad_json" }, 400);
  }

  try {
    switch (body.action) {
      case "link": {
        const slackUserId = String(body.slack_user_id ?? "").trim().toUpperCase();
        if (!/^[UW][A-Z0-9]{2,}$/.test(slackUserId)) return json({ error: "bad_slack_user_id" }, 400);
        const token = crypto.randomUUID();
        let channel: string;
        try {
          channel = await dm(slackUserId);
        } catch {
          return json({ error: "slack_user_not_found" }, 404);
        }
        const { error } = await admin.from("slack_links").upsert({
          user_id: uid, slack_user_id: slackUserId, confirm_token: token,
          confirmed_at: null, created_at: new Date().toISOString(),
        });
        if (error) throw error;
        const text = "疲れログを、この Slack につなぎますか？";
        await slack("chat.postMessage", {
          channel, text,
          blocks: [
            section(`*${text}*\nつなぐと、自己申告（だいたい30分おき）がこの DM にも届きます。\n心当たりがなければ押さないでください。`),
            { type: "actions", elements: [{
              type: "button", style: "primary", action_id: "link_open",
              text: { type: "plain_text", text: "つなぐ" },
              url: pageLink({ c: token }),
            }] },
          ],
        });
        return json({ ok: true });
      }

      case "status": {
        const { data } = await admin.from("slack_links").select("slack_user_id, confirmed_at").eq("user_id", uid).maybeSingle();
        return json({ linked: !!data?.confirmed_at, pending: !!data && !data.confirmed_at, slack_user_id: data?.slack_user_id ?? null });
      }

      case "unlink": {
        await admin.from("slack_links").delete().eq("user_id", uid);
        return json({ ok: true });
      }

      case "ask": {
        const { data: link } = await admin.from("slack_links").select("slack_user_id, confirmed_at").eq("user_id", uid).maybeSingle();
        if (!link?.confirmed_at) return json({ error: "not_linked" }, 409);

        const since = new Date(Date.now() - MIN_ASK_INTERVAL_S * 1000).toISOString();
        const { count } = await admin.from("mobile_prompts").select("key", { count: "exact", head: true })
          .eq("user_id", uid).gte("created_at", since);
        if ((count ?? 0) > 0) return json({ error: "too_often" }, 429);

        // 古い問いを片付ける（1日より前）
        await admin.from("mobile_prompts").delete().lt("created_at", new Date(Date.now() - 86_400_000).toISOString());

        const timeoutMin = Math.min(MAX_TIMEOUT_MIN, Math.max(1, Number(body.timeout_min) || 10));
        const key = crypto.randomUUID();
        const expiresAt = new Date(Date.now() + timeoutMin * 60_000).toISOString();
        const { error } = await admin.from("mobile_prompts").insert({ key, user_id: uid, expires_at: expiresAt });
        if (error) throw error;

        const channel = await dm(link.slack_user_id);
        const text = "今の疲れ度合いは？（0〜100）";      // スマホの通知に出る文
        const posted = await slack("chat.postMessage", {
          channel, text,
          blocks: [
            section("*今の疲れ度合いは？*\nボタンを押すと、PC と同じバーが開きます"),
            { type: "actions", elements: [{
              type: "button", style: "primary", action_id: "bar_open",
              text: { type: "plain_text", text: "バーで答える" },
              url: pageLink({ k: key, e: String(Date.parse(expiresAt)) }),
            }] },
          ],
        });
        await admin.from("mobile_prompts").update({ slack_channel: posted.channel, slack_ts: posted.ts }).eq("key", key);
        return json({ key, expires_at: expiresAt });
      }

      case "finish": {
        const { data: p } = await admin.from("mobile_prompts").select("*")
          .eq("key", String(body.key ?? "")).eq("user_id", uid).maybeSingle();
        if (!p) return json({ error: "not_found" }, 404);
        if (p.status === "waiting") await admin.from("mobile_prompts").update({ status: "closed" }).eq("key", p.key);

        const when = `（${hm(p.created_at)} の申告）`;
        const pcValue = Number.isInteger(body.fatigue) && body.fatigue >= 0 && body.fatigue <= 100 ? body.fatigue : null;
        let text: string;
        switch (body.result) {
          case "slack": text = `✅ 記録しました${p.fatigue != null ? `：*${p.fatigue}*` : ""}${when}`; break;
          case "pc": text = `💻 PC で答えました${pcValue != null ? `：*${pcValue}*` : ""}${when}`; break;
          case "skip": text = `今回は答えませんでした${when}`; break;
          default: text = `⌛ 時間切れで締め切りました${when}`;
        }
        if (p.slack_channel && p.slack_ts) {
          await slack("chat.update", { channel: p.slack_channel, ts: p.slack_ts, text, blocks: [section(text)] });
        }
        return json({ ok: true });
      }

      default:
        return json({ error: "bad_action" }, 400);
    }
  } catch (e) {
    console.error(e);
    // 原因を Mac に見せる（Slack や データベースのエラー名だけ。鍵は入らない）
    const detail = e instanceof Error ? e.message : (e as { message?: string })?.message ?? String(e);
    return json({ error: "server_error", detail: detail.slice(0, 200) }, 500);
  }
});
