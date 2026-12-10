---
name: Recruiting
description: A daylight strip bay where a candidate is a progress strip.
colors:
  bay: "#1b3a34"
  bay-deep: "#142e29"
  ground: "#e4efe6"
  paper: "#f7fbf6"
  ink: "#14211c"
  ink-soft: "#2c463c"
  line: "#c5d6cb"
  stage-needs-review: "#1b3a34"
  stage-new: "#3d5c52"
  stage-needs-review: "#1b3a34"
  stage-scored: "#1f7a4d"
  stage-below: "#e0a106"
  stage-shortlisted: "#1d4e89"
  stage-interview: "#0f6e6a"
  stage-offer: "#6e4b16"
  stage-hired: "#145c38"
  stage-rejected: "#a33b32"
  ring-hard: "#1f7a4d"
  ring-soft: "#1d4e89"
  ring-cultural: "#8a5a08"
  cobalt: "#1d4e89"
  focus: "#1d4e89"
  alert-ink: "#7a241e"
typography:
  display:
    fontFamily: "Barlow, sans-serif"
    fontSize: "clamp(2.4rem, 4vw, 4rem)"
    fontWeight: 600
    lineHeight: 0.95
    letterSpacing: "-0.03em"
  headline:
    fontFamily: "\"Barlow Condensed\", sans-serif"
    fontSize: "1.45rem"
    fontWeight: 600
    lineHeight: 1.45
    letterSpacing: "0.04em"
  title:
    fontFamily: "Barlow, sans-serif"
    fontSize: "1.35rem"
    fontWeight: 600
    lineHeight: 1.45
  body:
    fontFamily: "Barlow, sans-serif"
    fontWeight: 500
    lineHeight: 1.45
    fontFeature: "tabular-nums"
  label:
    fontFamily: "\"Barlow Condensed\", sans-serif"
    fontWeight: 600
    lineHeight: 1.45
    letterSpacing: "0.06em"
rounded:
  none: "0px"
spacing:
  stack: "0.35rem"
  control: "0.45rem"
  field: "0.55rem"
  row: "0.6rem"
  band: "0.75rem"
  gutter: "0.85rem"
  rail: "0.9rem"
  block: "1rem"
  page: "1.5rem"
  case: "1.6rem"
components:
  header:
    backgroundColor: "{colors.bay}"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "0 1.5rem"
    height: "4.5rem"
  button:
    backgroundColor: "{colors.bay}"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.85rem"
  button-hover:
    backgroundColor: "{colors.bay-deep}"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.85rem"
  button-quiet:
    backgroundColor: "transparent"
    textColor: "{colors.bay}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.85rem"
  button-bar:
    backgroundColor: "transparent"
    textColor: "{colors.paper}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.85rem"
  button-bar-hover:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.bay}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.85rem"
  input:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    padding: "0.45rem 0.55rem"
    width: "100%"
  mark:
    backgroundColor: "{colors.bay}"
    textColor: "{colors.paper}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "0.1rem 0.4rem"
  mark-pending:
    backgroundColor: "{colors.stage-below}"
    textColor: "{colors.ink}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "0.1rem 0.4rem"
  mark-running:
    backgroundColor: "{colors.stage-shortlisted}"
    textColor: "{colors.paper}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "0.1rem 0.4rem"
  mark-done:
    backgroundColor: "{colors.stage-scored}"
    textColor: "{colors.paper}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "0.1rem 0.4rem"
  mark-failed:
    backgroundColor: "{colors.stage-rejected}"
    textColor: "{colors.paper}"
    typography: "{typography.label}"
    rounded: "{rounded.none}"
    padding: "0.1rem 0.4rem"
---

# Design System: Recruiting

## Overview

**Creative North Star: "Daylight strip bay"**

Recruiting is a daylight working desk. The field is ground, the work sits on paper, and a bay bar carries the wordmark and the two destinations. A candidate is a progress strip: a full-height solid stage rail, then the name, then the scores. Hard, soft, and cultural are rings, read before the evidence. The same rail runs through the pipeline and the position table.

The system is flat and rectangular. Strokes are 2px. Corners are square. Reading type is self-hosted Barlow, 500 for text and 600 for titles. Barlow Condensed 600 carries labels, column heads, and the wordmark. Figures are tabular. The only motion is a score ring drawing once from empty to its value. Reduced motion shows the finished ring.

Stage is a solid ink. Scores are rings. A white board, a pale pill, and a row of naked numbers are outside this world.

**Key Characteristics:**

- Ground field, paper sheets, bay bar
- Solid stage inks on rails and column heads
- Three ring tones: hard, soft, and cultural
- Square corners and a 2px stroke
- One animation, on the score ring only

## Colors

Daylight greens for the field and the bar, eight solid stage inks for progress, and three ring tones for the score. The scheme is light only.

### Primary

- **Bay** (#1b3a34): The bar, the primary button, the caret, text selection, the scrollbar thumb, and the default table rail. Text on bay is paper.
- **Bay deep** (#142e29): The primary button's hover fill.

### Secondary

Stage inks are solid. They paint the pipeline column head, the strip rail, and the case rail. Text on a stage ink is paper, except below threshold.

- **New** (#3d5c52): The new stage.
- **Scored** (#1f7a4d): The scored stage, the done mark, and the rail of an open position.
- **Below threshold** (#e0a106): The below-threshold stage and the pending mark. Text on this ink is ink.
- **Shortlisted** (#1d4e89): The shortlisted stage and the running mark.
- **Interview** (#0f6e6a): The interview stage.
- **Offer** (#6e4b16): The offer stage.
- **Hired** (#145c38): The hired stage and the Passed heading.
- **Rejected** (#a33b32): The rejected stage, the failed mark, a closed position's rail, gap text, and the alert border.

### Tertiary

- **Hard** (#1f7a4d): The hard score ring.
- **Soft** (#1d4e89): The soft score ring.
- **Cultural** (#8a5a08): The cultural score ring. It is not the offer stage and not the below-threshold stage.
- **Cobalt** (#1d4e89): Links in running text. Links in the meta line are bay.
- **Focus** (#1d4e89): The 3px focus outline, offset 2px.
- **Alert ink** (#7a241e): Field errors and alert text, on paper.

### Neutral

- **Ground** (#e4efe6): The page field and the scrollbar track.
- **Paper** (#f7fbf6): Sheets, inputs, table cells, and the text on every stage ink except below threshold. Selection text on bay is paper.
- **Ink** (#14211c): Body text, the meta line, the ring number, and text on the below-threshold ink.
- **Soft ink** (#2c463c): Table heads and placeholders.
- **Line** (#c5d6cb): The stroke on sheets, strips, and the case, the ring track, and the rule above the lower band of a case.

### Named Rules

**The Solid Stage Rule.** A stage is a solid ink on a full-height rail or a column head. It is never a pale tint and never a pill.

**The Below Ink Rule.** Below threshold is the only stage ink that carries ink text. Every other stage ink carries paper text.

**The Shared Value Rule.** The soft ring, the shortlisted stage, cobalt links, and the focus outline are one blue. The hard ring and the scored stage are one green. Do not split them into lookalike colors.

## Typography

**Display Font:** Barlow (sans-serif)
**Body Font:** Barlow (sans-serif)
**Label Font:** Barlow Condensed (sans-serif)

**Character:** Barlow is the reading grotesque, 500 for text and 600 for titles. Barlow Condensed 600 is the scan face, tracked open. The pair is a desk: one large title, then condensed labels down a board. Figures are tabular from the root. No italic face is hosted.

The files are self-hosted woff2 in `frontend/src/fonts/`: Barlow 500, Barlow 600, and Barlow Condensed 600, each split into latin and latin-ext, `font-display: swap`. `font-synthesis` is none.

### Hierarchy

- **Display** (600, clamp(2.4rem, 4vw, 4rem), line-height 0.95, tracking -0.03em): Page titles and the candidate name. Titles wrap balanced.
- **Headline** (Condensed 600, 1.45rem, tracking 0.04em): Section titles and pipeline column heads. Column heads sit on the stage ink and drop the section margin.
- **Title** (600, 1.35rem): The Passed or Below threshold heading.
- **Body** (500, line-height 1.45, tabular figures): Reading text, form labels, and nav links. The root does not set a body size. Paragraphs, alerts, and history lines stop at 68ch.
- **Label** (Condensed 600, tracking 0.06em): The meta line at 1.2rem in ink, legends, status marks, and ring captions. Table heads are 1rem at 0.07em in soft ink. The wordmark and ring captions track at 0.08em. The wordmark is 1.7rem.

The wordmark, legends, marks, and ring captions do not declare a weight. Root weight is 500, and the only hosted Condensed file is 600, so that is the face that renders.

### Named Rules

**The Two Faces Rule.** Barlow reads, including form labels and nav links. Barlow Condensed is the wordmark, the headlines, the meta line, the table heads, the legends, the status marks, and the ring captions. It is not body copy.

**The Shipped Weights Rule.** The hosted faces are Barlow 500, Barlow 600, and Barlow Condensed 600. font-synthesis is none, so a weight that is not hosted is not part of the system.

## Layout

The page is a bay bar over a ground field. The bar is at least 4.5rem tall, padded 0 1.5rem, with a 1.5rem gap between wordmark, nav, and the log out control. Main is padded 1.75rem 1.5rem 3rem. Direct sections are paper sheets with a 2px line stroke, padded 0.2rem 1rem 1rem, stacked 1rem apart. A form in main stops at 40rem. A dialog or a strip form does not.

The pipeline is a horizontal row of columns, each 12.5rem wide and at least 8rem tall, gap 0.75rem, aligned to the start, scrolling on the inline axis. The case is a paper sheet, at least 70vh, gridded as a 1.15rem rail plus the body. The body is padded 1.6rem 1.6rem 2rem. When the three rings are present, the sheet splits into `minmax(0, 1.25fr)` and `minmax(18rem, 0.85fr)` with a 2.75rem column gap. A 2px line rule separates that split from the band below it.

Tables separate their rows by 0.6rem. Cells are paper, padded 0.85rem 0.9rem. The rail cell is 0.9rem wide. Login is a full-viewport gate: the same 4.5rem bay bar, with the wordmark only, then a paper card `min(24rem, calc(100% - 2rem))`, margin 4rem auto, padding 1.5rem 1.5rem 1.25rem, stroked 2px bay. Dialogs are paper, max-width 28rem, stroked 2px bay, padded 0.4rem 1rem 1rem.

Strips stack with a 0.35rem gap inside and 0.7rem 0.75rem 0.8rem of padding. Rings in a row gap 1.25rem. Nav links gap 1.4rem.

### Named Rules

**The 860 Rule.** 860px is the only breakpoint. Below it the header wraps to two rows, the score sheet stacks, the board stacks, and the case rail narrows from 1.15rem to 0.7rem. The type ramp stays put.

## Elevation & Depth

Flat. Depth is tonal: ground, then a paper sheet, then the bay bar. Nothing lifts, and nothing blurs. Hover changes a fill. Focus is a 3px solid outline in the focus color, offset 2px, not a glow.

### Shadow Vocabulary

- **Nav active** (`box-shadow: inset 0 -3px 0 var(--paper)`): The current destination in the bay bar. This is the only box-shadow.

### Named Rules

**The Flat Rule.** There is no drop shadow. Depth is ground, then paper, then the bay bar. Hover changes a fill. The only box-shadow is the inset 3px paper rule under the active nav link.

## Shapes

Corners are square. No radius is set anywhere, so buttons, fields, sheets, marks, column heads, and the bar are rectangles. The score ring is the only circle: a 120 viewBox, radius 46, stroke 12, starting at the top.

Strokes are 2px solid. Bay strokes buttons, inputs, selects, textareas, fieldsets, the login card, and dialogs. The line color strokes paper sections, strips, and the case. An alert is stroked in the rejected stage ink.

Rails are the thick rectangle. A strip rail and a table rail are 0.9rem. The case rail is 1.15rem, and 0.7rem below 860px. A rail is full height of its row or case.

### Named Rules

**The Square Rule.** Corners stay square. The circle belongs to the score ring.

**The Two-Pixel Rule.** Strokes are 2px solid. Bay strokes controls, the login card, dialogs, and fieldsets. The line color strokes sheets, strips, and the case. An alert is stroked in the rejected stage ink.

## Components

### Buttons

Square, weight 600, padding 0.45rem 0.85rem, 2px solid bay border, inherited Barlow.

- **Primary:** Bay fill, paper text. Hover fills bay deep. The border stays bay.
- **Quiet:** A `type="button"` inside a form. Transparent fill, bay text, bay border. The fill stays transparent on hover.
- **Bar:** Log out, in the bay bar. Transparent fill, paper text, paper border. Hover fills paper and types bay.
- **Disabled:** Opacity 0.45, `not-allowed` cursor.
- **Focus:** The 3px focus outline.

### Cards / Containers

- **Corner style:** Square.
- **Background:** Paper, on ground.
- **Shadow strategy:** None. See Elevation & Depth.
- **Border:** 2px line on a section, a strip, and the case. 2px bay on the login card and a dialog.
- **Internal padding:** Section 0.2rem 1rem 1rem. Case body 1.6rem 1.6rem 2rem. Strip body 0.7rem 0.75rem 0.8rem. Dialog 0.4rem 1rem 1rem. Login card 1.5rem 1.5rem 1.25rem.

A strip is a two-column grid, 0.9rem rail plus the body, with 0.55rem between strips. The case is the same idea at reading size: rail plus body, optional split, then a lower band under a 2px line. The candidate name is the display title. The meta line follows it: profile, position, stage, and source, in Condensed at 1.2rem.

### Inputs / Fields

Paper fill, ink text, 2px bay stroke, padding 0.45rem 0.55rem, width 100%, square. Selects share that treatment. A textarea is at least 7rem tall and resizes vertically. The placeholder is soft ink at full opacity. Labels are a column, gap 0.35rem, Barlow 600, margin 0.85rem 0. A fieldset is stroked 2px bay; its legend is Condensed. Focus is the outline. It does not recolor the border. An identified field error is alert ink at weight 600.

### Navigation

The bar is bay, paper text, min-height 4.5rem. The wordmark is Condensed, 1.7rem, tracking 0.08em, uppercase, and it links to Positions. It is the only uppercase text. Nav links are Barlow at 1.15rem, paper, no underline, gap 1.4rem. The active link carries the inset 3px paper rule. Log out sits at the end of the row.

Below 860px the bar becomes a grid: wordmark and log out on the first row, nav on the second, padded 0.8rem 1rem, column gap 1rem, row gap 0.45rem. The login gate uses the same bar height and wordmark, with no nav and no log out.

### Stage rail

A full-height solid bar, `aria-hidden`, in the stage ink. On a strip it inherits the column's stage. On the case it inherits the case's stage. Width is 0.9rem on a strip or a table row, 1.15rem on the case, and 0.7rem on the case below 860px. A table rail defaults to bay. An open position uses the scored ink. A closed position uses the rejected ink. The header cell of that column is transparent.

### Score ring

Inline SVG, 8.5rem wide, in a wrapping row with a 1.25rem gap. The track is the line color. The arc is the hard, soft, or cultural tone, stroke 12 on a radius of 46 inside a 120 viewBox, rotated to start at the top. The number is Barlow 600 at 32px, ink, centered. An empty score shows an en dash and no arc, and the caption gains ": not scored". The caption is Condensed, tracking 0.08em, centered.

### Pipeline column

One column per stage, 12.5rem, at least 8rem tall. The head is the stage name in headline type, padded 0.55rem 0.7rem, on the stage ink, in the on-stage text color. Strips sit inside the column. Below 860px the board becomes a column and each stage column takes the full width.

### Status mark

A square inline block in Condensed, tracking 0.06em, padded 0.1rem 0.4rem. The word is the scoring status.

- **Pending:** Below-threshold ink, ink text.
- **Running:** Shortlisted ink, paper text.
- **Done:** Scored ink, paper text.
- **Failed:** Rejected ink, paper text.

### Pass or fail

The heading is the title size. Passed uses the hired stage ink. The fail heading uses #7a4a00, a literal on that heading alone. Gap lines use the rejected stage ink.

### Alerts

Paper fill, alert ink text, weight 600, 2px rejected stroke, padding 0.7rem 0.9rem, max width 68ch.

### Named Rules

**The One Draw Rule.** Each score ring draws once from empty to its value, 700ms, cubic-bezier(0.16, 1, 0.3, 1). prefers-reduced-motion shows the finished ring. Nothing else animates.

## Do's and Don'ts

### Do:

- **Do** paint the page field ground and put the work on paper.
- **Do** use bay for the bar, the primary button, the caret, the selection, and the default table rail, with paper as the text on bay.
- **Do** keep body copy, alerts, and history lines to a 68ch measure.
- **Do** keep figures tabular.
- **Do** draw score rings as inline SVG: track in the line color, arc in the hard, soft, or cultural tone, number in Barlow 600 at 32px.
- **Do** keep the focus outline 3px solid in the focus color, offset 2px.
- **Do** self-host Barlow 500, Barlow 600, and Barlow Condensed 600 as woff2.

### Don't:

- **Don't** round corners.
- **Don't** add a drop shadow or an offset shadow. The inset 3px paper rule under the active nav link is the only box-shadow.
- **Don't** show a stage or a scoring status as a pale pill.
- **Don't** animate anything except the score ring's single draw.
- **Don't** uppercase anything except the Recruiting wordmark.
- **Don't** use a face or a weight that is not hosted.
- **Don't** replace the three rings with a row of naked numbers.
- **Don't** add a shipping raster.
