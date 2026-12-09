# Product

<!-- impeccable:product-schema 1 -->

Facts come from `backlog/README.md` and the code. No one could be interviewed, so everything marked (inferred) is an assumption, not a confirmed answer.

## Platform

web

## Users
HR recruiters who screen candidates against open positions and move them through a hiring pipeline. (inferred: a small internal team, desktop first, used all day, comfortable with tables and forms.)

## Product Purpose
Ingest CVs, score each candidate against a position's job description on three planes (hard skills, soft skills, cultural fit), flag those below a threshold without deleting them, and write highlights for those who pass. Success: a recruiter reaches a decision on each candidate quickly and can see why.

## Positioning
Scoring against the JD and the company values profile, with a logged HR override when a candidate falls below the threshold.

## Operating Context
Pipeline board with nine stages in board order: New, Needs review, Scored, Below threshold, Shortlisted, Interview, Offer, Hired, Rejected (stored as new, needs_review, scored, below_threshold, shortlisted, interview, offer, hired, rejected). Candidates arrive by LinkedIn, job posting, email, manual upload or referral.

## Capabilities and Constraints
Routes: login, positions (list, form, pipeline board), candidates (list, detail), application detail. Stack: Vite, React, TypeScript, no UI library, no web fonts. Product name in the header: "Recruiting" (inferred from the page title).

## Brand Commitments
None confirmed. No logo or brand colors exist (inferred: none wanted; a light, restrained look with one accent was the approved default).

## Evidence on Hand
No testimonials, metrics or brand assets. None may be invented.

## Product Principles
- Calm and scannable: recruiters read many rows a day.
- Never hide why a candidate was scored or moved.
- Copy and behavior stay as they are; styling does not rename things.

## Accessibility & Inclusion
WCAG AA contrast, visible keyboard focus, usable at 390px wide. (inferred standard)
