const MAX_MESSAGE_LENGTH = 2000;

export async function sendMessage(message, signal) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
    signal,
  });
  if (response.status === 429) {
    throw new Error("Too many requests. Wait a moment and try again.");
  }
  if (!response.ok) throw new Error("LumaDesk is temporarily unavailable. Please try again.");

  const { answer, citations } = await response.json();
  if (typeof answer !== "string" || !answer.trim() || !Array.isArray(citations)) {
    throw new Error("LumaDesk returned an incomplete reply. Please try again.");
  }
  const sources = new Map();
  for (const citation of citations) {
    if (typeof citation?.title !== "string" || typeof citation.url !== "string") continue;
    try {
      const url = new URL(citation.url);
      if (url.origin === "https://support.optisigns.com" && !url.username && !url.password
          && url.pathname.startsWith("/hc/en-us/articles/")) {
        sources.set(url.href, { title: citation.title, url: url.href });
      }
    } catch {
      continue;
    }
    if (sources.size === 3) break;
  }
  return { answer, citations: [...sources.values()] };
}

export function createChat(request, onChange = () => {}) {
  let turns = [];
  let active = null;

  async function run(turn) {
    const controller = new AbortController();
    active = controller;
    turn.status = "pending";
    onChange();
    try {
      const reply = await request(turn.question, controller.signal);
      if (active !== controller) return;
      turn.reply = reply;
      turn.status = "answered";
    } catch (error) {
      if (active !== controller) return;
      turn.status = "failed";
      turn.error = error?.message || "Unable to send your question. Please try again.";
    } finally {
      if (active === controller) {
        active = null;
        onChange();
      }
    }
  }

  return {
    get turns() { return turns; },
    get pending() { return active !== null; },
    async submit(input) {
      const question = input.trim();
      if (active || !question || question.length > MAX_MESSAGE_LENGTH) return;
      const turn = { question };
      turns.push(turn);
      await run(turn);
    },
    async retry(turn) {
      if (!active && turns.includes(turn) && turn.status === "failed") {
        delete turn.error;
        await run(turn);
      }
    },
    reset() {
      const controller = active;
      active = null;
      turns = [];
      controller?.abort();
      onChange();
    },
  };
}
