# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **First audience: semester demo.** Teachers and examiners watch the app on a laptop or projector
  while the team (Shahid and Oulan) uploads sample reports from `data/dataset/`.
- **Later audience: patients and their families** who want to understand a lab report they just
  received (photo or PDF), before seeing a doctor.

## Product Purpose

Lab Report AI reads a medical lab report (CBC, LFT, RFT, Sugar, Dengue; English only) and tells the
reader, in plain English, what the results mean and what to do next. Success: within seconds the
reader knows the **condition, how serious it is, which specialist to see, and what to do** — and
that this is not a diagnosis.

## Positioning

The AI only reads and explains. A fixed, inspectable rule book (`medical_rules_v1.yaml`) decides
condition, severity and specialist. The language model never changes those decisions. This
separation is the product's core claim and must stay visible in the interface.

## Operating Context

- Pipeline: upload → Groq vision model reads the report → `normalize.py` converts units →
  `rules.py` applies the rule book → Groq text model explains.
- Severity levels from the rule book: normal (green), mild (yellow), moderate (orange),
  severe (red), critical (dark red, emergency).
- Critical findings show "Seek emergency medical care now" first, then the follow-up specialist.

## Capabilities and Constraints

- Frontend: one static `index.html`, plain HTML/CSS/vanilla JS, no frameworks, no build step.
- Files are never stored; they are sent to Groq for reading.
- The patient's name is never extracted or shown; only age and sex.
- Adults 18+ only; outside scope the app tells the user to see a doctor.
- The rule book is a draft and has not been reviewed by a doctor.

## Brand Commitments

- Name: **Lab Report AI**.
- The user named these sites as references: dhrhealth.com (favourite), asktia.com,
  onemedical.com, cliquestudios.com.

## Evidence on Hand

- 50 synthetic reports in `data/dataset/` (pdf, scan, photo, labels). No real patients,
  testimonials, accuracy figures or doctor endorsements exist; do not invent them.

## Product Principles

1. The rule book decides; the AI explains. Never blur the two.
2. Urgency first: the most important action is the first thing the reader sees.
3. Plain English, calm tone, never alarming beyond what the severity says.
4. Always honest that this is an automated reading, not a diagnosis.

## Accessibility & Inclusion

Severity must never be shown by colour alone (always a word too). Readable on a projector and
on a phone. WCAG AA contrast.
