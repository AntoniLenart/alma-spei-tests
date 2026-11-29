# Screenshots: manual run 2026-11-28

Screenshots of the [manual run of 2026-11-28](../../../docs/manual/runs/2026-11-28-antoni-full.md)
and its [exploratory sessions](../../../docs/manual/runs/2026-11-28-antoni-exploratory.md),
taken against dev `main` @ a722a1a on disposable local stacks with synthetic data only.
The one-time password in `chrome/A02-created.png` is blacked out.

| Folder | Browser | What |
| --- | --- | --- |
| `chrome/` | Chrome 158 | All scenarios, sessions and checks |
| `firefox/` | Firefox 157 (Playwright build) | Browser-focus scenarios |
| `edge/` | Edge 158 | Browser-focus scenarios |
| `chrome-xlsx/` | Chrome 158 | MAN-I-02 on its own fresh database |

## `chrome/`

| File | Case | Shows |
| --- | --- | --- |
| `A01-login.png` | MAN-A-01 | The sign-in form without a session |
| `A02-after.png` | MAN-A-02 | The sign-in form after a refused attempt (username cleared) |
| `A02-change.png` | MAN-A-02 | The forced password change |
| `A02-home.png` | MAN-A-02 | Start after the change |
| `A02-accounts.png` | MAN-A-02 | "Zarządzanie kontami" while loading |
| `A02-created.png` | MAN-A-02 | A new staff account and its one-time password box (redacted) |
| `A02-staff-weak.png` | MAN-A-02 | A weak new password refused |
| `A03-staff-after-reset.png` | MAN-A-03 | The staff window after the reset: "Sesja wygasła" inside the workspace |
| `A03-admin-after-save.png` | MAN-A-03 | The deactivated account, no save confirmation |
| `A03-deactivated-signin.png` | MAN-A-03 | Sign-in refused for the deactivated account |
| `D01-list.png` | MAN-D-01 | The donor list |
| `D02-zzz-before-clear.png`, `D02-empty.png` | MAN-D-02 | The empty state; the focus ring over the label |
| `D03-city-desc.png` | MAN-D-03 | Sorted by city, descending |
| `D04-card.png` | MAN-D-04 | A donor card with four-decimal amounts |
| `D05-edit.png`, `D05-saved.png`, `D05-empty-name.png` | MAN-D-05 | Editing, saved, empty name refused |
| `D06-conflict.png` | MAN-D-06 | The conflict message in the second tab |
| `I01-upload-empty.png`, `I01-upload-filled.png` | MAN-I-01 | The upload form |
| `I01-summary.png`, `I01-matched.png` | MAN-I-01 | The summary and the 100 % matches |
| `I03-duplicate.png` | MAN-I-03 | The duplicate file refused |
| `I04-summary.png`, `I04-explain-invalid.png` | MAN-I-04 | Invalid rows and their explanation |
| `I05-explain-negative.png` | MAN-I-05 | The negative amount |
| `I06-wrong-columns.png` | MAN-I-06 | The structural error |
| `I07z-after-failure.png`, `I07-stuck.png`, `I07x-retry-other-file.png` | Bug card on the retry mode | After a failed analysis, another file only gets "Ponów analizę tego samego pliku", which is refused |
| `I07-summary.png` | MAN-I-07 | Three exceptions |
| `I07-explain-jan.png`, `I07-after-choice.png`, `I07-after-settle.png` | MAN-I-07 | Candidates, the payment form, back on the summary |
| `I07-jakub.png`, `I07-already-included.png`, `I07-existing-payments.png` | Bug card on the in-file duplicate | Only database payments can be chosen as "already included" |
| `I08-queue.png` | MAN-I-08 | "Importy do dokończenia" |
| `I09-plan.png`, `I09-outcome.png`, `I09-undo-area.png` | MAN-I-09 | The change plan, the outcome, the undo area |
| `I10-history.png`, `I10-failed-outcome.png` | MAN-I-10 | The history; a failed analysis's outcome |
| `I11-after-escape.png`, `I11-undone.png` | MAN-I-11 | The dialog closed with Escape; the undone import |
| `I12-attempt2.png` | MAN-I-12 | The re-import as a new batch |
| `ACC-start-tab.png`, `ACC-skip-link.png` | ACC-01, ACC-02 | Keyboard focus on Start; the skip link |
| `N390-*.png` | ACC-13 to ACC-15 | The main screens at 390 px, the menu open and closed |
| `Z200-explain.png` | ACC-16 | The exception panel at 683 px |
| `EXP2-new-donor-form.png`, `EXP2-reuse.png` | EXP-02 | A new donor prepared in the import; reusing it |
| `EXP3-offline.png` | EXP-03 | The upload while offline |
| `EXP4-long-name-list.png`, `EXP4-long-name-card.png` | EXP-04 | A very long name in the list and on the card |

## `firefox/` and `edge/`

The same set in both browsers: `start.png`, `D01.png`, `D04.png`, `D05-empty-name.png`,
`focus-ring.png` (the focus ring on "Edytuj dane"), `I01.png`, `I04.png`, `I09.png` and `I11.png`,
for MAN-D-01, MAN-D-04, MAN-D-05, MAN-I-01, MAN-I-04, MAN-I-09 and MAN-I-11.

## `chrome-xlsx/`

`I02-plan.png`: the change plan of `bank-valid.xlsx` (MAN-I-02).
