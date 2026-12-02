# P11b reports (summaries)

PR #36 into `dev` (dev-shortcuts-colours). Built directly by the orchestrator.

| Reviewer | Result | Fixed |
|---|---|---|
| code-reviewer | No critical. Important: debounced colour save lost on panel reload; "?" ignored on radios | Save by value + restore pending pick after load; text-like inputs only; key repeat; refresh before no-op check; reload after failed save |
| user-tester | Live colour, permissions, "?" rules, phone 390 px pass. Note: arjun is also a Design team admin in the seed (anika is the plain member) | "←/→" line reworded; 44 px × and account menu item on touch |
| ui-ux-designer | Contrast passes in all 6 palettes × 2 modes (fill ≥ 4.2:1, initials ≥ 4.8:1); soft/deep shade split acceptable | Deep coral #dc2626, deep amber #b45309; dashed ring on Default; legend names the chosen colour |

Deferred: palette message hits show the author avatar (room colour unused there); no JS tests for colour frames; docs/images screenshots still pre-colour.
Screenshots: `screenshots/` (colours-details-v2, shortcuts, design-colours-grid, user-test-*).
