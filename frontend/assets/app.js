import { createChat, sendMessage } from "./chat.js";

const form = document.querySelector(".composer");
const input = document.querySelector("#question");
const send = document.querySelector(".send");
const welcome = document.querySelector("#welcome");
const transcript = document.querySelector("#transcript");
const scroller = document.querySelector("#chat-scroll");
const announcement = document.querySelector("#announcement");
const chat = createChat(sendMessage, render);

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content) node.textContent = content;
  return node;
}

function appendInline(parent, content) {
  const pattern = /!?\[([^\]\n]*)\]\([^\n]*?\)|`([^`\n]+)`|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*/g;
  let end = 0;
  for (const match of content.matchAll(pattern)) {
    parent.append(content.slice(end, match.index));
    const [, label, code, strong, emphasis] = match;
    if (label !== undefined) parent.append(label);
    else if (code) parent.append(element("code", "", code));
    else if (strong) parent.append(element("strong", "", strong));
    else parent.append(element("em", "", emphasis));
    end = match.index + match[0].length;
  }
  parent.append(content.slice(end));
}

function answerBody(answer) {
  const body = element("div", "answer-body");
  let list = null;
  let code = null;
  let paragraph = null;
  for (const line of answer.split(/\r?\n/)) {
    if (/^\s*```/.test(line)) {
      if (code) {
        const pre = element("pre");
        pre.append(element("code", "", code.join("\n")));
        body.append(pre);
        code = null;
      } else {
        code = [];
      }
      list = null;
      paragraph = null;
      continue;
    }
    if (code) {
      code.push(line);
      continue;
    }
    const item = /^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/.exec(line);
    if (item) {
      const type = item[1] ? "ul" : "ol";
      if (list?.localName !== type) {
        list = element(type);
        if (type === "ol") list.start = Number(item[2]);
        body.append(list);
      }
      const entry = element("li");
      appendInline(entry, item[3]);
      list.append(entry);
      paragraph = null;
      continue;
    }
    list = null;
    if (!line.trim()) {
      paragraph = null;
      continue;
    }
    const heading = /^\s*#{1,6}\s+(.+)$/.exec(line);
    if (heading) {
      const node = element("h3");
      appendInline(node, heading[1]);
      body.append(node);
      paragraph = null;
      continue;
    }
    if (!paragraph) {
      paragraph = element("p");
      body.append(paragraph);
    } else {
      paragraph.append(" ");
    }
    appendInline(paragraph, line.trim());
  }
  if (code) {
    const pre = element("pre");
    pre.append(element("code", "", code.join("\n")));
    body.append(pre);
  }
  return body;
}

function renderReply(turn) {
  const group = element("div", "reply");
  group.append(element("span", "reply-author", "LumaDesk"));
  if (turn.status === "pending") {
    group.append(element("p", "pending", "Looking through the Help Center…"));
  } else if (turn.status === "failed") {
    const retry = element("button", "retry", "Try again");
    retry.type = "button";
    retry.disabled = chat.pending;
    retry.addEventListener("click", () => {
      input.focus();
      void chat.retry(turn);
    });
    const detail = turn.error === "Failed to fetch" ? "Connection lost. Please try again." : turn.error;
    group.append(element("p", "error", detail), retry);
  } else {
    group.append(answerBody(turn.reply.answer));
    if (turn.reply.citations.length) {
      const sources = element("ul", "sources");
      for (const { url, title } of turn.reply.citations) {
        const link = element("a", "source-link");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.append(element("span", "source-type", title));
        const arrow = element("span", "source-arrow", "↗");
        arrow.setAttribute("aria-hidden", "true");
        link.append(arrow);
        link.append(element("span", "source-url", "Article URL: " + url));
        const item = element("li");
        item.append(link);
        sources.append(item);
      }
      group.append(sources);
    }
  }
  return group;
}

function render() {
  const hasTurns = chat.turns.length > 0;
  welcome.hidden = hasTurns;
  transcript.hidden = !hasTurns;
  transcript.replaceChildren(...chat.turns.map((turn) => {
    const item = element("article", "turn");
    const question = element("div", "question", turn.question);
    const label = element("span", "visually-hidden", "You asked: ");
    question.prepend(label);
    item.append(question, renderReply(turn));
    return item;
  }));
  const latest = chat.turns.at(-1);
  if (!latest) announcement.textContent = "New chat started.";
  else if (chat.pending) announcement.textContent = "LumaDesk is looking for an answer.";
  else if (latest.status === "failed") announcement.textContent = "The question could not be answered. Try again.";
  else announcement.textContent = "LumaDesk has replied. The reply is in the conversation.";
  updateComposer();
  requestAnimationFrame(() => {
    if (!chat.turns.length) scroller.scrollTop = 0;
    else if (chat.pending) scroller.scrollTop = scroller.scrollHeight;
    else {
      const reply = transcript.lastElementChild?.querySelector(".reply");
      reply?.scrollIntoView({ block: "nearest" });
    }
  });
}

function updateComposer() {
  send.disabled = chat.pending || !input.value.trim();
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
}

function submit(question) {
  if (chat.pending || !question.trim()) return;
  input.value = "";
  input.focus({ preventScroll: true });
  void chat.submit(question);
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  submit(input.value);
});

input.addEventListener("input", updateComposer);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit(input.value);
  }
});

for (const suggestion of document.querySelectorAll("[data-question]")) {
  suggestion.addEventListener("click", () => submit(suggestion.dataset.question));
}

document.querySelector(".new-chat").addEventListener("click", () => {
  input.value = "";
  chat.reset();
  input.focus({ preventScroll: true });
});
