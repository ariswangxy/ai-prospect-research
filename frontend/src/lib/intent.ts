/**
 * Mirror of backend/prospect/intent.py quick_intent: greetings, acknowledgements and
 * nonsense are ignored in the browser, with no request at all. The server applies the
 * same rules again, so this is only a shortcut.
 */
const GREETING =
  /^(hi|hii+|hello|hey|heya|hiya|yo|sup|howdy|good (morning|afternoon|evening)|thanks?|thank you|thx|ty|cheers|ok|okay|k|kk|cool|great|nice|awesome|got it|sounds good|perfect|test|testing|ping|hmm+|yes|no|yep|nope|sure|bye)( (there|again|so much|a lot|claude|all|guys|everyone|you))*$/;
const ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890"];

function keyboardRun(w: string) {
  if (/(.)\1\1/.test(w)) return true;
  for (let i = 0; i + 4 <= w.length; i++) {
    const part = w.slice(i, i + 4);
    if (ROWS.some((r) => r.includes(part) || [...r].reverse().join("").includes(part))) return true;
  }
  return false;
}

function nonsense(w: string) {
  if (w.length < 4) return false;
  if (keyboardRun(w)) return true;
  return [...w].filter((c) => "aeiouy".includes(c)).length / w.length < 0.2;
}

/** A company in capitals ("IBM", "HGTV", "3M"): few vowels, but a name. "ASDF" is still noise. */
function acronym(text: string) {
  const t = text.trim();
  return /^[A-Z0-9][A-Z0-9&]{1,5}$/.test(t) && /[A-Z]/.test(t) && !keyboardRun(t.toLowerCase());
}

/** "greeting" | "invalid" when the message should do nothing; null otherwise. */
export function quickIntent(text: string, awaitingAnswer = false): "greeting" | "invalid" | null {
  const t = text.toLowerCase().replace(/[^\w\s'&-]/g, " ").replace(/\s+/g, " ").trim();
  if (!t) return "invalid";
  // A reply to the assistant ("yes", "sure", "you tell me") is for the AI to interpret.
  if (awaitingAnswer) return null;
  if (GREETING.test(t)) return "greeting";
  if (acronym(text)) return null;
  const words = t.match(/[a-z]+/g) ?? [];
  if (words.length && words.length <= 3 && words.every(nonsense)) return "invalid";
  if (!/[a-z]/.test(t) || t.length < 3) return "invalid";
  return null;
}

const THANKS = /^(thanks?|thank you|thx|ty|cheers)\b/;

/**
 * The reply to a casual message, made in the browser: no request, no AI, no cost.
 * `afterResearch`: results are on screen, so point at what can be done with them.
 */
export function localReply(text: string, intent: "greeting" | "invalid", afterResearch: boolean) {
  const t = text.toLowerCase().trim();
  if (intent === "invalid") {
    return afterResearch
      ? "I didn’t catch that. Try “Show high-fit companies” or “Find decision-makers at all high-fit companies”."
      : "I didn’t catch that. Send your company’s name or website, or try the sample.";
  }
  if (THANKS.test(t)) return "You’re welcome.";
  return afterResearch
    ? "Hi! Ask about these prospects, filter them, or find contacts."
    : "Hi! What’s your company’s name or website? Or try the sample.";
}
