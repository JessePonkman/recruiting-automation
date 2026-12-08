# Design

Operate-mode app UI for recruiters: calm, scannable, light theme. One global stylesheet, `frontend/src/styles.css`, keyed on semantic elements; a few classes (`brand`, `badge`, `login`, `board`, `board-card`) where semantics are not enough. Direction was a pinned default (inferred, not user-confirmed): light, restrained, one accent.

## Color
Restrained: neutrals plus one accent. Tokens in `:root`.
- Page `#f5f6f8`, surface `#fff`, text `#1e2630`, muted text `#5a6573`, borders `#d5dae1`, field border `#7a8494` (3:1+ on page and surface).
- Accent `#1f5fa6` (hover `#174a83`, tint `#e6eef8`): links, primary buttons, active nav, focus ring.
- Danger `#a1262b` on `#fcebeb` for `[role=alert]`. Open badge `#185a2c` on `#e3f4e8`.

## Typography
System stack (`system-ui`, Segoe UI, Roboto, Arial). No web fonts. h1 1.75rem, h2 1.25rem, h3 1rem, body 1rem/1.5, table headers 0.8125rem semibold muted. Tabular numerals in tables. Paragraphs capped at 70ch.

## Layout
Header: brand link "Recruiting", then the Main nav, then Log out. Content is centered, max 72rem, 1.5rem padding (1rem under 40rem). Radius 8px everywhere. Table cells wrap (first column breaks words only when needed, other columns stay on one line); under 40rem the table scrolls horizontally inside its box. The pipeline board is 8 fixed-width (15rem) columns in a horizontally scrolling row.

## Components
- Nav link: muted; active (`[aria-current=page]`) gets the accent tint.
- Button: solid accent; every `type=button` (Log out, Edit-in-dialog, Cancel, Add candidate, Generate highlights, copy) is outlined/secondary; submit buttons are primary; disabled is grey.
- Inputs: stacked label above full-width field (textareas 8rem min, vertical resize); `aria-invalid` gets a danger border and the field error text under the label is danger-colored; focus shows a 3px accent ring (`:focus-visible` is global).
- Cards: `section`/`article` with a border, no shadow; `[role=dialog]` adds a soft offset shadow.
- Badge: pill; `open` is green, anything else neutral. Text is the raw status.
- Login: centered card.

## Motion
Only a 150ms background transition on buttons, applied only under `prefers-reduced-motion: no-preference`.
