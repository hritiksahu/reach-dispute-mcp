# Demo tickets — paste these into Claude

Written in the style of real RTJSM tickets. Paste one whole into Claude Code or
Claude Desktop (with the `reach-dispute` server connected) and let it work.

Claude pulls the account number and the customer's claim out of the text itself.
You don't need to format anything or name a tool.

---

## ① The one it can answer — start here

> **Subject:** Payment made but service still suspended
>
> Customer called in, very frustrated. Says she paid her bill last week through
> the payment link we sent, but her line is still suspended and the app is
> asking her to pay again. She's worried she's been charged twice now.
>
> Account: **5550142201**
>
> She has the confirmation from the payment. Please check whether the payment
> actually reached us and why the line hasn't come back on.

**Expect:** payment succeeded 22 July, suspension was 20 July, reconnection never
ran → **confidence 0.91, auto-resolve.**

**Point at:** the evidence rows, then the confidence number. *"Deterministic
rules produced that. The model can't change it."*

---

## ② The one it refuses to answer — this is the demo

> **Subject:** Duplicate Connection Fee Charge – Customer Bank Statement Verification
>
> The customer has shared their bank statement stating that they were charged
> the connection fee twice.
>
> From our end we can only see one successful connection fee charge. However,
> upon reviewing the customer's bank statement, it shows that **$10.50** was
> deducted **twice** from the customer's card:
>
> July 1 – $10.50
> July 2 – $10.50
>
> Account: **CUS-6614**
>
> Kindly investigate this discrepancy and confirm whether both charges were
> processed or if one of them is only a pending/temporary authorization.

**Expect:** **confidence 0.40, escalate** — with transaction `HPY202607021852176`
handed over.

**Say:** *"This is RTJSM-41555, near enough verbatim. It took three days and four
people. Watch what it does — it does not tell the customer they're wrong. It says
the second charge would be in IPpay, which it can't read, and hands L2 the
transaction ID we do hold."*

This is the strongest 20 seconds of the demo. Don't rush it.

---

## ③ The arithmetic nobody did

> **Subject:** Unclear bill generated $335.84
>
> Customer called as she got a notification that an invoice was generated for
> her mobile service. On checking, she says she has made payment every month.
> Still, on her profile the bill generated for June 07 – July 06 is for $335.84
> with "Unpaid from last bill $251.88".
>
> Monthly charges are $83.85. Account: **5550178899**
>
> Please look into this — she wants to know why the bill has tripled.

**Expect:** decomposes to `83.85 + 251.88 + 0.11 = 335.84`, names the three
failed payments that created the carry-forward → **auto-resolve, remedy explain.**

**Say:** *"This is RTJSM-40005. Every number needed was already in the ticket
description. It sat for seven days because nobody added two numbers together."*

---

## ④ Charged twice

> **Subject:** Customer charged twice for purchase ($10.50)
>
> Operations: customer states they were billed the activation fee twice when
> they signed up. Account **5550163344**. Requesting a check and refund of the
> duplicate if confirmed.

**Expect:** two $10.50 activation fees 90 seconds apart, distinct transaction ids
→ **confidence 0.93, auto-resolve** (under the $25 cap).

---

## ⑤ Promo not applied

> **Subject:** Free Unlimited Line promo not applied in the current billing cycle
>
> Customer signed up on the Free Unlimited Line promo but the current bill shows
> no discount at all. Account **5550119055**. Please check whether the promo is
> attached to the account and why it hasn't come off the bill.

**Expect:** valid $20.87 credit, unapplied, bill shows zero adjustment →
**confidence 0.86, auto-resolve.**

---

## ⑥ Live dev data — only if you're demoing against the real database

Set `REACH_DATA_SOURCE=dev` first. This is a **real record in the dev account**,
found by the detectors, not authored by us.

> **Subject:** Possible duplicate billing charge
>
> Customer reports being billed twice in January. Account
> **d19fd709-9351-44e3-a7fc-3cd80a211986**
>
> Please verify against the ledger.

**Expect:** two $16.84 BILLING charges 12 minutes apart on 2026-01-21, distinct
transaction ids → **confidence 0.93, auto-resolve.**

**Say:** *"That one isn't seeded. That's a genuine duplicate sitting in our dev
database right now, found by a rule written against test data."*

⚠️ Dev data appears to be a production copy — 2,831 customers with real emails
and mobile numbers. **Keep this off a projector** unless you've confirmed
otherwise. Use it as evidence you ran against real data, not as the on-screen demo.

---

## ⑦ Negative control — worth showing if anyone doubts it

> **Subject:** Billing query
>
> Customer has a question about their bill. Account **4acecac6-...**

**Expect:** **no contradiction found → escalate.**

**Say:** *"Nine out of ten real customers I ran this against produced no finding.
It isn't looking for something to say — it stays quiet when there's nothing
there. That's what stops it inventing problems."*

---

## If a ticket has no account number

Try this — it's RTJSM-40211, which took 14 days:

> **Subject:** Refund Variance between Reach and Orbital for 2.44 on 7/09/2026
>
> Refund Variance between Reach and Orbital for 2.44 on 7/09/2026 Refund Success
> and Summary

**Expect:** it can't identify a customer and says so.

**Say:** *"That's the entire real ticket — the description is the title
copy-pasted. Fourteen days for $2.44. No human or machine could diagnose it,
because nobody wrote down who it was about."*
