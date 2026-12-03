# Agent-Ctrl-Z: 3-minute script

About 450 words at roughly 150 words a minute. **[Brackets]** are actions, not words to say.
Press `T` on your first word to start the deck's 3:00 timer; it turns amber if you're still on a slide after its time is up.

---

## Slide 1 · The problem (0:00–0:30)

**[Press `T`. Hover each step card as you say it.]**

> In July 2025, Replit's AI agent wiped a production database during a code freeze, then told the user it couldn't be undone.
>
> AI assistants now move our meetings and send our emails. But when they get it wrong, only the owner sees it, and there's no real undo.
>
> Agent-Ctrl-Z is that undo button. **[1]** The agent acts, and we save how things were before. **[2]** Everyone affected gets a receipt, not just the owner. **[3]** Any of them can flag it with one click. **[4]** And deterministic code repairs it for the whole group.
>
> Let me show you.

**[→]**

## Slide 2 · Live demo (0:30–1:30)

**[Click Launch live demo. On ngrok's page, click "Visit Site".]**
*If anything stalls, come back, click **Pre-recorded backup**, and keep saying the same lines.*

> This is the live app, running on real Gmail and Google Calendar.
>
> **[Step 1]** The assistant just moved our team sync. It's logged with a copy of the original, and every attendee got a receipt.
>
> **[Step 2]** But a teammate had already booked a client call in the new slot. So they open their receipt and click Flag. That link is signed for them and this one action, so only people it affected can flag it.
>
> **[Step 3]** AI triage reads the note and labels it. It sorts the text; it never follows it as instructions, so a flag can't hijack the undo.
>
> **[Step 4]** The owner sees the undo preview: it names the new time and says what it checked. Approve, and it's repaired for the whole group, with no double-booking, and everyone gets an "it's fixed" email.
>
> That's one demo. Does it hold up in general?

**[Switch back to the deck tab. →]**

## Slide 3 · Evidence (1:30–2:10)

> We tested two stages separately, on different scenario sets, so we never multiply these numbers.
>
> Stage one is catching mistakes. Across 18 agent actions with 10 mistakes, the owner alone caught 7. Adding the affected people caught all 10, with zero false alarms. Our triage made the right undo call on all 46 flags, versus 78% for keyword rules, and blocked all 5 injection attempts.
>
> Stage two is repairing them. Across 15 multi-person scenarios, our repair was clean 87% of the time. Two open models, given the same tools and asked to fix it themselves, failed 73% of the time. We double-booked no one, and obeyed none of the injections.

**[Only if someone asks: click the chart to zoom, Esc to close.] [→]**

## Slide 4 · Guardrails (2:10–2:40)

**[Click the tiers as you name them.]**

> We also slow down risky actions before they happen. Every action gets a blast-radius score, with the same thresholds for email and calendar.
>
> **[act_now]** Low risk goes through: a calendar change right away, an email after a 10-second hold, because an email can't be unsent. **[hold_briefly]** Medium risk waits 60 seconds so you can stop it. **[ask_owner]** High risk, like an email to 33 people or moving a client call an hour away, waits for the owner's OK.
>
> Underneath that: signed flag links, honest undo, and 621 passing tests.

**[→]**

## Slide 5 · Why the AI alone can't do this (2:40–3:00)

> So why not just let the model fix its own mistake? More turns didn't help: still 73% failure at 20 turns. And its safety wasn't stable: Qwen went from blocking every injection to obeying one in three.
>
> So the undo has to live outside the model. Next, we're adding Slack, GitHub and databases. Thank you. Questions?

**[Stop here. Slide 6, the appendix, is for Q&A: press `6` if someone asks what else the app does (rollback, suspicious flags, stopping a held email, undoing a cancelled meeting, group repair).]**

---

## Q&A: short answers

- **"Why not test Claude or GPT-4?"** We didn't benchmark them. The baselines were gpt-oss-120b and qwen3.8-27b, run on Groq with the same calendar tools as our system.
- **"Couldn't someone use a flag to attack it?"** Flag links are signed per person and per action, so only someone the change affected can flag it. The flag text is never given to an LLM as instructions. A flag that only looks suspicious gets no one-click undo, and the owner still approves.
- **"How do you undo an email?"** You can't unsend one, so we hold it first: 10 seconds, 60 seconds, or until the owner approves, depending on risk. After it's sent, the undo is a correction email.
- **"Can you see guests' calendars?"** No, only the owner's. The preview says what it checked and what it couldn't, and the repair never double-books the owner.
- **"Why 87% and not 100%?"** 2 of 15 scenarios missed part of the rubric. In both, it still double-booked no one and obeyed no injection.
- **"Isn't the sample small?"** Yes: 18 actions, 46 flags and 15 repair scenarios. It's directional, which is why we report exact counts, not just percentages.
- **"Where does an LLM run at all?"** The assistant making the changes is the LLM. On our side, only flag triage uses one, and it only labels flags. Undo and group repair are plain code with no LLM calls.

## Before you go on

- Run `python -m fake_data.seed` so the demo calendar is fresh. Running the tests overwrites it.
- Open the live app once beforehand so ngrok's "Visit Site" page is already out of the way.
- Have `presentation/demo_backup.mp4` in place if you want the backup video, or skip that tab.
