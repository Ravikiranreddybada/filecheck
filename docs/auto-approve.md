# Auto-approve (V2)

How the system decides that a file can go to the customer with no staff action, how the limit was set, and how far to trust it. Plan section 9 has the rules; this page has the results.

Code: [`backend/app/orders/auto.py`](../backend/app/orders/auto.py) (the decision), [`backend/app/orders/calibrate.py`](../backend/app/orders/calibrate.py) (the limit), [`backend/app/samples/labelled.py`](../backend/app/samples/labelled.py) (the labelled set).

## 1. The decision

An item is judged when it enters review after payment.

1. **Hard checks.** If any one fails, auto-approve stops for that item. A high score cannot override this. The hard checks are:
   - every check of the last pipeline run passed
   - a final file exists
   - the item is not flagged for staff (weak OCR, fields the customer changed, an output note)
   - for documents, the customer confirmed the fields
2. **Score, 0 to 100.** The score is made from the margins the checks measured:
   - **Photo:** the lowest of sharpness, grain, plain-background share, background level and head tilt. Each part is 100 when clearly fine and 50 at the edge of its rule.
   - **Document:** OCR confidence × 100.
   - **Signature:** how close the ink fill is to the middle of the spec's range.
3. **Limit.** At or above the limit, the item is approved and delivered. Below it, the item goes to the staff queue with the reason.

## 2. The switch

An admin sets the mode on the ops **Auto-approve** page, or with `POST /api/ops/auto`. It takes effect for the next item that enters review. Every change is recorded as an alert of type `auto_mode`.

| Mode | What happens |
|---|---|
| `off` | Nothing is recorded. Staff review every file. |
| `shadow` (the default) | A `shadow` decision records what the system *would* do. Staff still decide. **Analytics → Shadow vs staff** compares the two. |
| `on` | Files that pass get approved with no staff action. A fixed 10% of them, chosen by item id, also get a staff **audit** after delivery. A bad audit raises an `audit` alert. |

Turn it `on` only after shadow mode shows **0** under "would have approved a file staff sent back" over a useful number of orders.

## 3. How the limit was chosen

```bash
cd backend && uv run python -m app.cli calibrate          # prints the result
cd backend && uv run python -m app.cli calibrate --apply  # also saves the limit
```

**The labelled set:** 100 made-up photos, 60 good and 40 bad. Each one is the public-domain sample portrait with one controlled change. Labels come from **how each file was made**, never from our own checks.

| Group | Change | Label |
|---|---|---|
| good (60) | Tilt up to ±3°, light blur (σ ≤ 1.0), noise ≤ 4, wall tint ≤ 12 | A careful person would accept it |
| soft (10) | Blur σ 1.6 to 2.3 | Send back |
| grainy (10) | Noise σ 14 to 22 | Send back |
| grey wall (10) | Background darkened by 45 to 70 levels | Send back |
| tilted (10) | Turned a further 6.5° to 9° the way the head already leans | Send back |

The set is split in two halves by position. The limit is the **lowest whole number that approves no bad file in the tune half**. The other half is used only to report. It is never used to choose.

**Result (2026-12-24):**

| Half | Good approved | Bad approved | 95% upper bound on bad approved |
|---|---|---|---|
| tune | 16 of 30 | 0 of 20 | 14% |
| report | 19 of 30 | 0 of 20 | 14% |

**Limit: 57.** This is the default `AUTO_APPROVE_THRESHOLD` in `app/core/config.py`. The test `test_calibrated_limit_is_the_config_default_and_holds_on_the_report_half` fails if a change to the checks or the score moves it.

### How far to trust it

- 0 errors in 20 unseen bad files still allows a true error rate of up to about **14%**. That is the one-sided 95% bound. This is why shadow mode and the 10% audit exist.
- The margin is thin. The best-scoring soft photo scored 56.2, just under the limit of 57.
- Grainy, grey-wall and soft files passed every hard check. Only the score stopped them.
- About 4 in 10 good photos still go to staff. That is the price of approving no bad file in the set.
- The set covers photos only. Documents use the same limit on OCR confidence. For documents, the hard checks do most of the work: a weak read under 0.85, and fields the customer changed, both send the file to staff.
- Every file in the set comes from one portrait. Real photos vary much more, so treat these numbers as a floor for testing, not a promise.

## 4. What calibration found and fixed

Building the labelled set showed three problems in the first version of the score:

1. **Noise raised the sharpness number.** Grainy photos scored 62 to 86, as high as good ones, and no limit could stop them.
   - Fix: a separate `grain` measurement on the face. It is the mean difference from a 3×3 median filter.
   - Good photos measure 0.69 to 0.89. Grainy ones measure 2.04 to 3.05.
   - Grain is measured only. It never rejects a file, so it always shows as passed.
2. **A grey wall still counted as a "100% plain" background.**
   - Fix: the background check now also reports the wall's level, for example `100% plain white, level 251`.
   - Good walls measure 240 and up. Grey walls measured 183 to 203.
   - The UK check-only spec asks for a *light* wall, so its target is 200.
3. **The tilt measure is rough, and the first labels were wrong.** MediaPipe's eye points read +7° of turn as −3.0°. The portrait already leans about 2.7°, so turning it the "other" way left a head within the 8° rule. Those files were labelled bad by mistake. "Tilted" files now turn further the same way. The measure itself is still rough; this is a known limit.

## 5. Changing the score or the checks

1. Change the code.
2. Run `python -m app.cli calibrate`.
3. If the limit moves, update `auto_approve_threshold` in `app/core/config.py` and the table in section 3.
4. Run the full test suite.
5. Never tune on the report half. If it shows a bad file approved, add more bad cases to the set. Don't nudge the limit to fit that half.
