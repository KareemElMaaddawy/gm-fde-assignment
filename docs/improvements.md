# Improvements for later

Known limits and ideas found while planning and building. **Not part of v1: never build from it unasked.** Each one says what happens today, so it can be explained in the demo. Feature ideas are in [WISHLIST.md](WISHLIST.md), designs cut earlier in [backlog.md](backlog.md). Numbers were measured on the supplied data while planning iteration 1.

## Conflict check

| # | Today | Could be improved by |
|---|---|---|
| I1 | **Can miss a conflict (tier 0), until iteration 2.** The rules today clear an incomplete name on the other side. Decided 2026-11-30 and in spec 5: incomplete is never clear. Tried on the real files: first name, surname, "Mrs." and surname, and "husband" or "my boss" with the full name, are held or refused for 134 of 134 clients who are people, and the company forms for 49 of 49. None of 719 real names is refused. Cost: one-word companies (Uber, Loblaws) go to the receptionist | Know well-known one-word companies |
| I2 | **Can miss a conflict (tier 0).** Names are compared by spelling, not sound (spec 9), and only one wrong letter is always caught. With two, 85% of client and 88% of adverse names are held. The backlog's 98% did not reproduce | A sound-alike key |
| I3 | **Can miss a conflict (tier 0).** Nicknames, such as "Bill" for William: 20 of 37 clients and 28 of 39 adverse people held, on a short list of nicknames | A nickname table |
| I4 | **Can miss a conflict (tier 0).** The caller names nobody, or the model passes on the wrong words. A sentence around a name is not caught: "Nina Osgood from work" passes as a full name | Iteration 2 prompt and evals. Name matching cannot catch it |
| I5 | `other` parties, such as a house vendor across from our client, are not held (discovery D2) | Ask the firm whether people across a deal should be |
| I6 | A client who is being defended by their insurer, and names that insurer, goes to the receptionist. Can affect 28 matters | Tell "my insurer" apart from a dispute with it |
| I7 | Someone who names one of the 7 insurers as the other side goes to the receptionist, even if their claim is really against the driver | Ask the firm whether an instructing insurer counts as a client |
| I8 | An existing client who names only part of a company on their own matter gets the normal check, so may be held | Ask which company they mean |
| I13 | A verified company is checked by its own name only. Its contact person is not compared with adverse parties. Today none has the same name as one, and one is close | Ask the firm whether the contact counts |
| I14 | **Can miss a conflict (tier 0).** As the other side, "City of X", "Town of X" and similar names without a legal suffix are never held, even if X is a private business. Accepted as an edge case: no client has such a name today | Keep a list of real public bodies |

## Routing

| # | Today | Could be improved by |
|---|---|---|
| I9 | 14 of 365 open matters cannot be told apart by area and topic if the caller names nobody. Hand over | One more question, without listing matters |
| I10 | Product liability has no topic (4 matters), so it does not count in ranking | Add the topic |
| I11 | Holidays are not known, so "next business day" is any weekday | A holiday calendar |
| I12 | "Wei Chen" does not match a matter's "Estate of Wei Chen", so a client who leaves out "estate of" counts as having a new problem | Drop "estate of" when comparing with a client's own matters |
