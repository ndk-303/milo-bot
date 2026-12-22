import assert from "node:assert/strict";
import test from "node:test";
import { createChat, sendMessage } from "./assets/chat.js";

const question = "How do I add a YouTube video?";
const article = { title: "YouTube", url: "https://support.optisigns.com/hc/en-us/articles/123" };
const reply = { answer: "Sample answer", citations: [article] };

test("blank input and repeat clicks never create extra requests", async () => {
  let calls = 0;
  const chat = createChat(async (message) => {
    assert.equal(message, question);
    calls += 1;
    return reply;
  });
  await chat.submit("  \n ");
  const pending = chat.submit(` ${question} `);
  await chat.submit(question);
  await pending;
  assert.equal(calls, 1);
  assert.deepEqual(chat.turns, [{ question, status: "answered", reply }]);
});

test("retry reuses the failed turn", async () => {
  let calls = 0;
  const chat = createChat(async () => {
    if (++calls === 1) throw new Error("offline");
    return reply;
  });
  await chat.submit(question);
  assert.equal(chat.turns[0].status, "failed");
  await chat.retry(chat.turns[0]);
  assert.deepEqual(chat.turns, [{ question, status: "answered", reply }]);
});

test("reset aborts in-flight work and ignores a response arriving late", async () => {
  let finishFirst;
  let signal;
  const chat = createChat((message, currentSignal) => {
    if (message !== question) return Promise.resolve(reply);
    signal = currentSignal;
    return new Promise((resolve) => { finishFirst = resolve; });
  });
  const pending = chat.submit(question);
  chat.reset();
  assert.equal(signal.aborted, true);
  await chat.submit("Next question");
  finishFirst({ answer: "Old reply", citations: [] });
  await pending;
  assert.deepEqual(chat.turns, [{ question: "Next question", status: "answered", reply }]);
});

test("transport uses the chat contract and only returns up to three unique help center URLs", async (t) => {
  const signal = new AbortController().signal;
  const additional = [456, 789, 1234].map((id) => ({
    title: String(id),
    url: `https://support.optisigns.com/hc/en-us/articles/${id}`,
  }));
  t.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/api/chat");
    assert.equal(options.method, "POST");
    assert.equal(options.signal, signal);
    assert.deepEqual(JSON.parse(options.body), { message: question });
    return {
      ok: true,
      json: async () => ({
        ...reply,
        citations: [
          article,
          article,
          { title: "Bad scheme", url: "javascript:void(0)" },
          { title: "Different host", url: "https://example.com" },
          ...additional,
        ],
      }),
    };
  });
  assert.deepEqual(await sendMessage(question, signal), {
    answer: reply.answer,
    citations: [article, ...additional.slice(0, 2)],
  });
});
