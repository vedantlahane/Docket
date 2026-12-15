# Docket Frontend Design System

Implemented in [tokens.css](../frontend/src/styles/tokens.css), [AppShell.tsx](../frontend/src/features/shell/AppShell.tsx), [ShortcutsSheet.tsx](../frontend/src/features/shell/ShortcutsSheet.tsx), and [frontend/src/ui/](../frontend/src/ui/index.ts).

---

## 1. Core Principles & Layout

- **One page, one question, one action**: Focused single-column reading layout (`max-w-column` = `42.5rem` / `680px`) with `px-4 pt-10 pb-32 sm:pt-16` page framing and a sticky top bar (`max-w-table` = `60rem` / `960px`).
- **Wide-column exception**: `AppShell` switches `<main>` to `max-w-table` (`960px`) only for dense tabular or split-pane document views (`/log`, `/policies`, `/claims/$claimId/document`, and `/claims/$claimId/fix-fields`).
- **Flat, hairline-structured surfaces**: Zero box shadows (`--shadow-none: none`), `1px` `--color-line` dividers, `0px` border radius (`--radius-none`) on containers/buttons/sheets, and `2px` radius (`--radius-input`) on inputs only.
- **Touch targets & motion**: Minimum `44px` (`min-h-11`) height on buttons, inputs, and primary navigation items; `200ms ease-out` root view transitions collapsing to `0ms` under `prefers-reduced-motion: reduce`.

---

## 2. Color Tokens & Dark Mode

Defined in [tokens.css](../frontend/src/styles/tokens.css) using CSS custom properties mapped into Tailwind `@theme`. Dark mode activates via `[data-theme="dark"]` or `prefers-color-scheme: dark` (unless `[data-theme="light"]` is explicitly set).

| Token | Light | Dark | Usage |
| --- | --- | --- | --- |
| `--docket-paper` (`bg-paper`) | `#fafaf7` | `#0f0f0e` | Primary page canvas |
| `--docket-paper-2` (`bg-paper-2`) | `#f3f3ee` | `#171716` | Subtle surface / hover / disabled fill |
| `--docket-ink` (`text-ink`) | `#121211` | `#f3f3ef` | Primary text, primary buttons, focus ring |
| `--docket-ink-2` (`text-ink-2`) | `#5e5e59` | `#a6a6a0` | Secondary labels and section headings |
| `--docket-ink-3` (`text-ink-3`) | `#8a8a84` | `#6e6e69` | Muted metadata and disabled text |
| `--docket-line` (`border-line`) | `#e7e7e1` | `#262624` | Hairline dividers and input borders |
| `--docket-risk-high` (`risk-high`) | `#c8372d` | `#ff6b5e` | High/critical indicator dots & destructive border |
| `--docket-risk-mid` (`risk-mid`) | `#b7791f` | `#e5a93d` | Medium/warning indicator dots |
| `--docket-risk-low` (`risk-low`) | `#2e7d5b` | `#4fc08d` | Low-risk/compliant indicator dots |
| `--docket-highlighter` (`bg-highlighter`) | `rgba(245, 226, 122, 0.6)` | `rgba(245, 226, 122, 0.25)` | `::selection`, evidence citations, OCR bounding boxes |

- **Signal restraint**: Risk colors appear as compact status dots paired with text labels (`Dot`) and destructive action outlines; highlighter tint is reserved for text selection, citation highlights, and OCR bounding-box overlays.

---

## 3. Typography

Self-hosted via `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` (weights `400` and `600`):

- **Families**: `--font-sans` (`"Geist Variable"`) for prose and controls; `--font-mono` (`"Geist Mono Variable"`) for shortcuts, IDs, timestamps, and tabular figures (`tabular-nums` on `Amount` and counters).
- **Scale**:
  - `--text-meta`: `0.75rem` (`12px`, line-height `1.5`)
  - `--text-body`: `0.875rem` (`14px`, line-height `1.5`, default document size)
  - `--text-lead`: `1.25rem` (`20px`, line-height `1.5`)
  - `--text-value`: `3rem` (`48px`, line-height `1.1`, tracking `-0.02em`)
  - `--text-hero`: `6rem` (`96px`, line-height `1.1`, tracking `-0.02em`)

---

## 4. UI Primitives & Route Architecture

- **Core primitives** ([frontend/src/ui/](../frontend/src/ui/index.ts)): `Amount`, `Button` (`primary`, `outline`, `destructive`, `text`), `Command`, `Dialog`, `Dot`, `Empty`, `ErrorState`, `Field`, `Hairline`, `Input`, `Kbd`, `MockMarker`, `PageTitle`, `Row`, `SafeMarkdown`, `Select`, `Sheet`, `Skeleton`, `Sonner`, `Switch`, `Table`, `Tabs`, `TextLink`, `Textarea`, `Tooltip`.
- **Application routes** (`frontend/src/routes/`):
  - Public / Entry: `/login`, `/` (role-based redirect)
  - Employee & Shared: `/submit`, `/claims`, `/inbox`
  - Claim Workspace (`/claims/$claimId/`): overview (`index`), `evidence`, `document`, `fix-fields`, `trace`, `ask`
  - Reviewer & Admin: `/queue`, `/insights`, `/log`
  - Admin only: `/policies`

---

## 5. Keyboard-First & Accessibility Conventions

- **Focus & Skip Link**: Global `:focus-visible` `2px` solid `--color-ink` outline with `2px` offset, plus a visually hidden `Skip to content` anchor targeting `#main-content`.
- **Role-scoped shortcuts** (defined in [ShortcutsSheet.tsx](../frontend/src/features/shell/ShortcutsSheet.tsx) and automatically suppressed while typing in inputs/textareas):
  - **General**: `Ctrl/Cmd+K` (command palette), `?` (shortcuts sheet), `Esc` (back or close panel)
  - **Navigation chords (`G` + key)**: `G Q` (Queue, reviewer/admin), `G C` (Claims), `G S` (Submit), `G B` (Inbox), `G I` (Insights, reviewer/admin), `G L` (Log, reviewer/admin), `G P` (Policies, admin)
  - **Queue & Claim review** (`reviewer` / `admin`): `J` / `K` (next/previous row), `Enter` (open row), `A` (approve), `R` (reject), `E` (escalate), `C` (ask for clarification)
