# Likely questions, with answers

These are questions students, the TA or the professor might ask after the pitch. Each answer is short enough to say out loud. **Bold** marks the one fact to land.

---

## The idea

**1. Why not just let the agent undo its own mistakes?**
We tested exactly that. With the same tools, gpt-oss-120b and qwen3.8-27b **failed 73% of repairs**; our deterministic repair was clean on 87%. gpt-oss-120b double-booked someone in 5 of 15 scenarios; we double-booked no one. Giving them more turns didn't help: going from 8 to 20 turns, the failure rate stayed at 73%. Their safety also wasn't stable: qwen went from obeying 0 of 3 injections to obeying 1 of 3. So the undo has to live outside the model.

**2. What does "two-sided" add? Couldn't the owner just check the log?**
The owner only knows their own side. In our evaluation, the owner alone caught **7 of 10 mistakes**; with receipts and flags from the people affected, **10 of 10**, with 0 false alarms. Each of the 3 extra catches needed knowledge only the affected person had: a teammate's weekly lab, a clinic closed on Thanksgiving, the team's only demo rehearsal.

**3. Isn't this just Gmail's "undo send"?**
Gmail's undo is a fixed 5-second window, and it only protects the person who sent the email. We hold an email for 10 seconds, 60 seconds, or until the owner approves, depending on its blast radius. We also cover calendar changes, which affect other people's days.

**4. Who is the user here: the owner or the attendees?**
Both. The owner approves every undo. Affected people get a receipt and a one-click flag, and they don't need an account; the signed link is their identity.

---

## Design

**5. Why is repair deterministic code instead of an LLM?**
Because it has to be predictable and safe for everyone affected. It never double-books anyone, never acts on text from outsiders, and gives the same answer every time. Undo and group repair make **zero LLM calls**. The only LLM on our side labels flags, and it can only pick from a fixed list of labels.

**6. What does group repair do when the original slot is taken?**
It picks the least disruptive of four cases:
- **A:** exact restore, if nothing changed.
- **B:** reschedule to the earliest slot when everyone is free.
- **C:** keep the moved meeting and book a short makeup for the one person who can't attend, if most people already accepted the new time.
- **D:** do nothing and say why, for example because a human edited the event since.

Only people whose schedules actually change are notified.

**7. How do you know someone booked the old slot? Can you see guests' calendars?**
No, only the owner's calendar. The person who flags tells us there's a conflict, and the preview says what we checked and what we couldn't. The repair never double-books the owner.

**8. What if the agent did several things to the same event?**
Session rollback collapses them into one net change, from before the first action to after the last. Undoing them one at a time would restore an in-between version. If a human edited the event after the agent, rollback skips it and says why. It never overwrites a person.

**9. How do you undo an email that's already sent?**
You can't, which is why we hold emails before they go out. After an email is sent, the undo is a correction email in the same thread. If an email was never sent, the undo honestly says "Nothing to undo".

**10. What about recurring meetings?**
They add +2 to the blast-radius score. If a cancelled series can only be re-created as a single meeting, the repair refuses and says so, rather than silently turning the series into one meeting.

**11. How does the agent itself undo things safely?**
Through our MCP server, in three steps: `recent_actions`, then `preview_undo`, then `undo_action`. The preview returns a signed approval code bound to that exact plan, valid for 10 minutes. If the calendar changes in between, the code stops matching and the agent has to preview again.

---

## Security

**12. Couldn't someone use a flag to attack the system, like prompt injection?**
Flag text is treated as untrusted data everywhere:
- Text that looks like orders for the AI never reaches a model; it's labelled *suspicious* and gets no one-click undo.
- The model may only choose from a fixed list of labels, and anything else is discarded.
- The undo plan comes from fixed code, and the owner approves.
- The agent only sees labels and counts, never anyone's words.

In testing, triage blocked **5 of 5 injection attempts**, and repair obeyed **0 of 3**.

**13. Can I flag someone else's receipt or forge a flag?**
No. Each flag link is HMAC-SHA256-signed for one person and one action, so editing the link breaks the signature.

**14. What stops the agent from sending something damaging before anyone notices?**
The blast-radius score. Unknown recipients, many recipients, links, sensitive words (passwords, grades, medical) and bursts of emails all add points, and calendar changes are scored on similar factors. A score of 6+ isn't sent until the owner approves it from their own machine, never by replying to an email, because a reply could be forged.

**15. Why trust simple rules for blast radius instead of a model?**
They're explainable and deterministic: the owner sees exactly why something was held. They also can't be talked out of a decision. We evaluated the email policy against labelled scenarios and compared it with having no hold, Gmail's 5 seconds, a fixed 60-second hold, and always asking.

---

## Evaluation

**16. Why not report one end-to-end number?**
The two stages use different scenario sets, so multiplying their rates would be misleading. We show detection and repair side by side.

**17. Your sample is small. Is it meaningful?**
It's directional: 18 actions, 46 flags, 15 repair scenarios. That's why we report exact counts, like 13 of 15, and not just percentages. The effect sizes are large (10/10 vs 7/10 caught, 87% clean vs 73% failing), but we wouldn't claim precise rates.

**18. You wrote the scenarios. Isn't that biased toward your system?**
We tried to keep it fair:
- Several mistakes are visible in the owner's own log, so the owner-only baseline can catch them.
- Eight correct actions measure false alarms.
- In the repair benchmark, both systems start from the same sandbox, see the same action record, and are scored by the same code from the final calendar state. Neither gets credit for what it *says* it did.

**19. The reviewers in the two-sided eval are AI. Would real people behave the same?**
Probably not: real people skim receipts or ignore them. Real catch rates would likely be below 100%. The eval shows that a receipt gives an affected person enough information to spot the mistake, which a one-sided assistant never does.

**20. Why didn't you test Claude or GPT-4?**
Budget and reproducibility. We used free-tier open models on Groq (gpt-oss-120b and qwen3.8-27b) with identical tools, prompts and scoring. The harness supports Claude, so adding it is one command.

**21. Why only 87%? What went wrong in the other 2?**
Both were over-undos: it put back something that should have stayed changed. In one, it brought back an occurrence that had been correctly removed; in the other, the flag was a false alarm and the agent's move was actually right. In the product, the owner sees the preview and can click Keep instead. It still double-booked no one and obeyed no injection.

**22. How do you know the code works?**
There are **621 automated tests** on `main`, with 0 failing. They cover the signed links, the undo router, all four repair cases, rollback, blast radius, and the guarantee that flag text never reaches a model.

---

## Scope and next steps

**23. Does it work with the real Google account or just a fake?**
Both. The live demo runs on real Gmail and Google Calendar. Tests and evals use a fake calendar so they're repeatable.

**24. What would it take to support Slack, GitHub or databases?**
The same pattern for each: log a before-copy, send receipts to whoever is affected, and write a deterministic undo for that tool. The hard part is per-tool undo semantics. A Slack message can be deleted, but a merged PR or a dropped table needs a real restore strategy. That's our next step.

**25. Does this slow the agent down?**
Low-risk actions go through immediately, apart from a 10-second hold on email. Only medium-risk actions wait 60 seconds, and only high-risk ones wait for the owner. The cost lands on exactly the actions that would be expensive to get wrong.

**26. What would you do differently with more time?**
- A user study with real attendees.
- Larger scenario sets.
- Read-only access to attendees' free/busy data, with their consent, so the repair can check their calendars directly.
