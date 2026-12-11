# PIB Website Redesign: Frontend Build Spec

**Site:** https://www.punjabiinbengaluru.com/
**Brief:** Front-end visual revamp only. Same stack, same routes, same backend, same forms.
**Reference files (ship with this spec):**
- `PIB_Website_Prototype_11_Boards.pdf`: the approved visual prototype. Pages 1–7 are desktop at 1440px, 8–9 are mobile at 390px, 10–11 are the shared header and footer.
- `reference_pib.css`: the stylesheet the prototype was drawn with. Use it as a visual reference for exact values, not as production code. Re-express it in the site's existing styling system (CSS modules, Tailwind, SCSS, whatever is there).
- Brand source: *PIB Brand Identity & Asset Guidelines v1.0*.

---

## 0. Ground rules

1. **Presentation layer only.** Do not change routes, APIs, form handlers, validation rules, auth, integrations, CMS or database. Restyle what exists.
2. **Keep every existing route:** `/`, `/events/`, `/about/`, `/team/`, `/join/`, `/contact/`, `/login/`. Keep URLs, SEO metadata, titles, OG tags.
3. **Keep every working function:** the join application submit, contact form submit, login, event "View Details", the Instagram links. The prototype shows illustrative states (form success panels, expandable event facts). Where the live site already has a real behaviour, keep it and only restyle it.
4. **No new content.** All copy in the prototype comes from the live site. Do not add testimonials, stats or event details. Placeholders are marked "to be supplied".
5. **No new dependencies** unless the existing stack needs one for fonts.
6. **Logo: never redraw, recolour, distort or recreate.** See §3.

---

## 1. Design tokens

### Colour

| Token | Hex | Use |
|---|---|---|
| `--midnight` | `#151B2F` | Primary dark surface (about 45% of the page) |
| `--ivory` | `#F3EDE2` | Primary light surface (about 33%) |
| `--wine` | `#5E1B2B` | Membership band, ticker band, feature surfaces (about 10%) |
| `--champagne` | `#C8AD7F` | Rules, diamonds, primary CTA fill, accents on dark (about 7%) |
| `--coral` | `#E07A5F` | **Fun** pillar only |
| `--sage` | `#8FAE9E` | **Knowledge** pillar only |
| Networking | `#C8AD7F` | Same as champagne |
| `--ink` | `#0D1120` | Body text on light, footer background |
| `--stone` | `#9C968A` | Metadata on dark only |

Derived tints (not in the brand sheet, needed for readable secondary text and layered surfaces):

| Token | Hex | Use |
|---|---|---|
| `--text-2` | `#4A4E5E` | Secondary text on ivory |
| `--ivory-2` | `#E8E0D0` | Alternate light section ("tile") |
| `--midnight-2` | `#1E2640` | Raised card on a midnight section |
| `--on-dark-2` | `rgba(243,237,226,.78)` | Secondary text on dark and wine |
| `--line-dark` | `rgba(200,173,127,.30)` | Hairlines on dark |
| `--line-ivory` | `rgba(21,27,47,.20)` | Hairlines on light |
| `--field-line` | `rgba(21,27,47,.55)` | Form field borders |

Pillar colours appear **only** on tags, top rules, dates and small diamonds. Never as large fills and never in the logo.

**Contrast, measured (WCAG):**

| Pair | Ratio | OK for |
|---|---|---|
| Ivory on Midnight | 14.7 | all text |
| Ivory 78% on Midnight / Wine | 9.3 / 7.1 | secondary text |
| Champagne on Midnight / Wine | 7.9 / 5.8 | text |
| Coral on Midnight / on Midnight-2 | 5.8 / 5.1 | text (dates, tags) |
| Sage on Midnight | 7.1 | text |
| Stone on Midnight / Ink | 5.8 / 6.4 | metadata |
| Ink on Ivory | 16.1 | body |
| `--text-2` on Ivory / Ivory-2 | 7.1 / 6.3 | secondary text |
| Wine on Ivory | 10.8 | labels, links |
| Midnight on Champagne | 7.9 | button text |

**Do not use on Ivory as text:** Stone (2.5), Champagne (1.9), Coral (2.5). Fine as non-text rules or diamonds only.

### Typography

| Role | Family | Notes |
|---|---|---|
| Headlines, editorial | **Instrument Serif** 400, regular and italic | One italic word per headline in an accent colour (champagne on dark, wine on light) |
| Body, UI, buttons | **Hanken Grotesk** 400 / 500 / 600 / 700 | |
| Dates, labels, metadata | **DM Mono** 400 / 500 | Uppercase, letter-spacing .16em, 11–12px |
| Gurmukhi / Kannada | **Anek Gurmukhi**, **Anek Kannada** 400 / 500 | Decorative script texture only (see §4) |

Scale (desktop):

| Style | Size / line-height | Tracking |
|---|---|---|
| H1 | `clamp(52px, 8vw, 116px)` / 0.98 | -0.02em |
| Page-hero H1 | `clamp(48px, 6.6vw, 96px)` | -0.02em |
| H2 | `clamp(40px, 5vw, 72px)` / 1.02 | -0.015em |
| H3 | `clamp(30px, 3.2vw, 44px)` / 1.08 | -0.01em |
| Event card title | 40px / 1.04 | -0.01em |
| Lead | 20px / 1.55, max 56ch | |
| Body | 16px / 1.65, max 62ch | |
| Small | 14px / 1.55 | |
| Mono label | 12px / 1.7, uppercase | .16em |

Headings use `text-wrap: balance`, body uses `text-wrap: pretty`. Load fonts from Google Fonts or self-host. Use `font-display: swap`.

### Spacing, radii, borders

- Page container: max-width 1440, side padding 80 (≥1100px), 40 (≤1100px), 20 (≤720px).
- Section vertical padding: 112 desktop, 80 tight, 72 / 56 on mobile.
- **Border radius is 0 on everything** except the arch shape (see below). Buttons, inputs and cards are square.
- Hairlines are 1px; pillar top rules are 2px.

### Breakpoints

`1100px` (tablet: 3 columns become 2), `900px` (header collapses to menu button; splits stack), `720px` (phone: single column, 20px gutters, full-width CTAs).

---

## 2. Components

**Buttons** (height 48, padding 0 26px, 15px / 600, square, no radius)
- `btn--gold`: champagne fill, midnight text. Hover: ivory fill. Primary CTA on dark surfaces.
- `btn--midnight`: midnight fill, ivory text. Hover: wine fill. Primary CTA on light surfaces.
- `btn--line-light`: transparent, 1px ivory (55%) border. Hover: champagne border and text. Secondary on dark.
- `btn--line-dark`: transparent, 1px midnight border. Hover: midnight fill.
- Text link: 600 weight, 1px underline offset 3px. Hover: champagne on dark, wine on light.
- Arrow glyph `→` in labels is intentional.

**Eyebrow:** 8px rotated-square diamond + mono uppercase label. Champagne on dark, wine on light.

**Header** (midnight, 88px, bottom hairline in `--line-dark`)
- Left: **monogram** at 44px high. Centre: Home · Events · About us · Our team · Contact. Right: Login (text) + champagne "Join the Club →" button.
- Active page: champagne text with a small champagne diamond 2px under the label (`aria-current="page"`).
- ≤900px: nav hides, 48×48 menu button toggles a stacked menu (links, then the champagne button).

**Footer** (ink background)
- 4 columns: seal (168px) + tagline | Explore | Community | Contact. Bottom bar with © and credit line.
- Decorative script texture bottom-right (see §4).
- Contact column uses the real phones and emails already on the site.

**Hero** (midnight): eyebrow, H1 with one italic champagne word, lead, CTA row, optional lattice texture on the right 58% (masked to fade in from the left). Inner pages use a shorter hero with no arch.

**Arch photo frame:** top-rounded (border-radius `999px 999px 0 0`), 4:5.2 (hero) or 3:4 (gallery, team). On the hero a 1px champagne outline arch is offset 18px up and right behind it. Real photography replaces the wine placeholder. Keep the shape, crop the photo to it. Every placeholder in the prototype is labelled "to be supplied".

**Ticker band:** wine strip with five mono labels separated by champagne diamonds.

**Pillar block (Fun / Knowledge / Networking):** 2px top rule in the pillar colour, diamond + serif name, mono sub-label, one sentence, then a list of offers (bold title + mono meta line) separated by hairlines. 3 columns desktop, 1 column phone.

**Event card** (on midnight section, card uses `--midnight-2`)
- Top row: pillar tag (outlined, mono, coloured diamond) left, "Past event" mono in stone right.
- Title (serif 40px, last word italic), date line (mono, pillar colour), venue (mono, ivory 78%), one-line description, "View details →" link.
- 4px bottom border in the pillar colour.
- Prototype expands extra facts inline. On the live site keep the existing View Details behaviour.
- A non-pillar event uses a stone tag (`Seva`).

**Reasons / ledger rows:** serif 40px title left, body right, hairline between rows.

**Benefits list** (wine section): champagne diamond + 18px text, hairline between.

**Timeline:** vertical 1px champagne line, rotated-square marker per stage, mono "Stage 0N" label, serif 36px title, body.

**Team card:** 3:4 arch portrait, serif 36px name, mono role in wine, 15px bio in `--text-2`. 4 columns desktop, 2 tablet, 1 phone.

**Form field:** label 13px / 600 above; input min-height 52, 1px `--field-line` border, transparent fill, 0 radius; focus: wine border + 2px wine outline. Required marker is a wine asterisk (`aria-hidden`), `required` stays on the input. Hint text 13px `--text-2`. Fieldset groups have a 1px midnight top rule with a serif 32px legend. Checkbox: 20px, `accent-color: wine`.

**FAQ:** native `<details>`/`<summary>`; serif 30px question; `+` / `−` marker in wine at right; hairlines between.

**Success panels** (join, contact): 1px wine bordered box, eyebrow, serif H3, one line. Illustrative only.

---

## 3. Logo rules (Brand Guidelines)

- Use only the approved artwork. **Prototype limitation:** only the seal PNG was available, so the small header monogram is keyed out of it. **Replace both with the master SVGs from the brand pack before shipping.** Do not ship the prototype's derived monogram.
- Minimum sizes: seal 150px, monogram 24px, horizontal lockup 180px wide. The prototype uses the monogram at 44px (header) and the seal at 168 / 240 / 260 / 320px.
- Clear space, backgrounds and colourways per the guidelines. Never put the logo on a photograph without a solid panel behind it.
- **Open question for the founder:** brand guidelines 1.0 and 2.0 show different monogram treatments. Confirm which is current before final assets.

---

## 4. Visual language

- **Lattice (Phulkari):** 48px repeating tile, hairline diagonals in champagne at 22% plus small diamonds at 55%. Used only as a quiet texture: hero right side, closing CTA, login left panel. On phones reduce to 40% opacity.
- **Script texture:** "ਪੰਜਾਬੀ" and "ಬೆಂಗಳೂರು" set huge (200–220px) at about 5–6% ivory, bottom-right of the footer and closing CTA. Hidden ≤900px. `aria-hidden`, with `lang="pa"` / `lang="kn"`. **Have a native reader confirm both words before launch.**
- **Diamonds:** 6–12px rotated squares as bullets, markers and eyebrow marks. Champagne unless it's a pillar element.
- **Champagne rule:** 1px, used for dividers and the quote border.
- Motion: none beyond 200ms colour transitions on buttons. Respect `prefers-reduced-motion`.

---

## 5. Pages

Section order top to bottom. All pages share the header and footer.

### 5.1 Home `/`
1. **Hero** (midnight, lattice): eyebrow "An exclusive community for Punjabis in Bengaluru"; H1 "Where Punjab meets *Bengaluru*"; lead "Meetups, career talks, curated trips and networking, among people who know what it is to be a long way from home."; CTAs: Join the Club → (`/join/`), Our story (`/about/`), Instagram (text link, `instagram.com/panjabi.in.bengaluru/`). Right: wine arch photo frame. Meta row: "900+ members · Serving Punjabis since 2021 · Bengaluru, Karnataka".
2. **Ticker band** (wine): Community meetups · Career talks · Curated trips · Cultural celebrations · Networking.
3. **Who we are** (ivory): H2 "The warmth of Punjab, in the *Garden City*"; paragraph; link "Read our full story →".
4. **Three ways to belong** (ivory-2): pillar blocks.
   - **Fun** (coral): Community meetups (Monthly · Bengaluru), Community trips (Seasonal · Coorg, Goa, Himachal), Cultural celebrations (Baisakhi · Lohri · Diwali).
   - **Knowledge** (sage): Career & business talks (Quarterly · Open to all), Guest speaker sessions.
   - **Networking** (champagne): Networking connects, Referrals and job leads.
5. **Recent events** (midnight): 3 event cards (Punjabi Mafia Night, Dink Dine & Connect, Code Red 3.0), link "All events →", then the line "Upcoming events will be listed here. Stay tuned, we are bringing something for you."
6. **Membership** (wine): H2 "Join the inner circle of *PIB*"; lead; champagne button "Apply for membership →"; "Applications are reviewed within 5–7 business days"; five benefits.
7. **Why we started** (ivory): three ledger rows: A sense of belonging · The power of connections · Cultural pride.
8. **Closing CTA** (midnight, lattice, script texture): "Your Punjabi tribe in Bengaluru is *waiting*"; Apply for membership → · Get in touch.

### 5.2 Events `/events/`
1. Hero: "What we *organise*".
2. **Upcoming** (ivory): bordered empty state "Stay tuned, we are bringing something for you." + member-notice line + "Join the Club →". Render real upcoming events here when they exist, using the event card on a midnight panel.
3. **Past public events** (midnight): 3-column grid of event cards, newest first. Data:

| Event | Date · time | Venue | Tag | Notes shown on expand |
|---|---|---|---|---|
| Punjabi Mafia Night | 12 Sep 2026 · 6:00 PM | Bellandur | Fun | ₹400 per person; exact venue shared after registration; optional after-party; queries: DM 9991429600 |
| Chabeel Langar | 28 Jun 2026 · 10:30 AM | Gurudwara Sahib Ulsoor Lake | Seva (stone) | Volunteers arrive 7:30–8:00 AM; voluntary contributions go to NGO work; digital certificate for volunteers |
| Dink, Dine & Connect | 27 Jun 2026 · 8:30 PM | Blitzz Sports Arena | Networking | Spots are limited |
| Smash, Eat & Connect | 20 Jun 2026 · 6:00 PM | Sportfit Whitefield | Networking | Spots are limited |
| Code Red 3.0 | 06 Jun 2026 · 8:30 PM | Suzy Q | Fun | Free walk-in for women, ₹2,000 for men; couples free until 9:30 PM; queries 9991429600 |
| Brown Munde Bash | 30 May 2026 · 8:00 PM | Fandom at Gilly's Redefined, Koramangala | Fun | none |
| RCB vs PBKS Live Match Screening | 17 May 2026 · 3:30 PM | PrimeGolf Brewing & Golfing, Whitefield · Chin Lung Resto-Bar, Koramangala | Fun | none |
| Saturday Punjabi Night | 04 Apr 2026 · 8:00 PM | The Terrace at Gilly's Redefined, Koramangala | Fun | Ladies free drink 8:30–10:30 PM; couples free entry until 10:30 PM; stag cover ₹1,000 redeemable; alcohol served; tables: DM or call 9991429600 |

Pull this from the existing events source. Do not hardcode.

### 5.3 About `/about/`
Hero "A home away from *home*" → story split (text left, seal 320px right) → Midnight quote strip "Your home away from home in Bengaluru." → "Built on three ideas" (Belonging · Growth · Culture, wine top rules) → Journey timeline (4 stages: first dinner meetup of about 20 people; past 100 members with first career talk and trip; the membership club; 900+ members) → arch photo gallery (4 placeholders: community meetup, career talk, trip, cultural celebration) → wine Instagram strip (`@panjabi.in.bengaluru`).

### 5.4 Team `/team/`
Hero "The people behind *PIB*" → 4 founder cards → wine strip "The team is growing" with Join / Get in touch.

| Name | Role | Bio |
|---|---|---|
| Mehakdeep Singh | Co-Founder & Community Lead | Leads community strategy, events and growth, with a focus on connecting Punjabis across India. |
| Karun Pabbi | Co-Founder & Operations Head | Oversees operations, networking events and career development programmes for members. |
| Karanbir Singh | Co-Founder & Creative Director | Shapes the community's visual identity, storytelling and cultural vision. |
| Preet Sahota | Co-Founder & Head of Events | Curates and leads the community's events and meetups. |

Portraits are placeholders. Use real photos in the 3:4 arch.

### 5.5 Join `/join/`
Hero (with seal 260px) → "What you get as a PIB member" 3×2 grid (Exclusive events · Networking · Career opportunities · Community trips · Cultural celebrations · Founder access, each with the site's one-line description) → **Application** (ivory-2): sticky left column with H2 and the review-time note, form on the right.

Form fields, in order. **Keep the existing field names, validation and submit handler.**

| Group | Fields (* required) |
|---|---|
| Personal details | Full name*, Age*, Email address*, Phone number* (hint: valid Indian mobile, e.g. 9876543210 or +91 98765 43210), Already a member of the PIB WhatsApp community?* (Yes/No), Registered WhatsApp number* |
| Professional details | Profession / role*, Company / organisation*, Area in Bengaluru*, How did you hear about us?* (Instagram, Friend / Referral, Attended an Event, Google Search, LinkedIn, Other) |
| Professional profile | Profile overview* (textarea), Career aspirations* (textarea), Top 5 skills, comma separated*, Are you a founder?*, Are you an entrepreneur?*, Are you an angel / seed investor?* (each Yes/No) |
| Social links | LinkedIn URL*, Instagram, Facebook, Twitter / X, GitHub, Kaggle, Other portfolio / link |
| A little about you | Why do you want to join PIB?* (textarea); checkbox: "I confirm that I have Punjabi roots and am currently living in Bengaluru. I agree to the community guidelines, and understand that membership is subject to approval by the PIB founding team." |

Submit button: "Submit application →". The prototype's success panel is illustrative. Use the site's real confirmation.

### 5.6 Contact `/contact/`
Hero "Get in touch with *us*" + "We typically respond within 24 hours" → two columns: left, details list (phones ×3, emails ×3 with "General community queries" note on the first, location, Instagram); right, form (Your name*, Email*, Phone, Subject* [Membership Enquiry, Event Information, Business Partnership, Collaboration, Media / Press, Other], Message*, "Send message →") → FAQ (5 `<details>`, first open by default).

### 5.7 Login `/login/`
Two-panel split. Left (midnight, lattice): seal 240px + "Your home away from *home* in Bengaluru." Right (ivory): eyebrow "Members", H1 "Member *login*", "Welcome back. Please sign in to your dashboard.", Email address, Password, full-width midnight "Sign in" button, "Not a member yet? Join the Club →". Stacks on ≤900px with the brand panel first. Keep the existing auth flow exactly.

---

## 6. Responsive behaviour

| Element | ≥1100 | 900–1100 | 720–900 | <720 |
|---|---|---|---|---|
| Container padding | 80 | 40 | 40 | 20 |
| Header | full nav | full nav, tighter gap | menu button | menu button, Join button moves into menu |
| Hero | 2 col (1.35 / 0.65) | 2 col | stacked, arch 340 max | stacked, CTAs full width |
| Pillars, event grid | 3 col | 2 col | 2 col | 1 col |
| Team grid | 4 col | 2 col | 2 col | 1 col |
| Footer | 4 col | 2 col | 2 col | 1 col |
| Join benefits | 3 col | 2 col | 2 col | 1 col |
| Join / Contact split | 2 col | 2 col | stacked | stacked |
| Form grid | 2 col | 2 col | 2 col | 1 col |
| Login | 2 panel | 2 panel | stacked | stacked |
| Script texture | shown | shown | hidden | hidden |

---

## 7. Accessibility

- Semantic landmarks: `header`, `nav` (labelled), `main`, `section` with `aria-labelledby`, `footer`. One `h1` per page.
- Every input has a real `<label for>`. Required fields keep `required`.
- Touch targets ≥ 44px. Visible `:focus-visible` outline: 2px wine on light, 2px champagne on dark.
- Text contrast ≥ 4.5:1 (table in §1). Do not put Stone, Champagne or Coral text on Ivory.
- Photo placeholders carry `role="img"` and an `aria-label`. Real photos need meaningful `alt`.
- Decorative texture and diamonds: `aria-hidden="true"`.
- Hamburger: `<button>` with `aria-label` and `aria-expanded`.
- Event details toggle: `<button aria-expanded>`.
- Respect `prefers-reduced-motion`.

---

## 8. Content to confirm before launch

1. **Spelling.** The live site uses "Panjabi" and "Bangalore". The prototype uses "Punjabi" and "Bengaluru" to match the brand guidelines. Confirm with the founders and apply consistently, including page titles and meta.
2. **Stats.** The live home hero shows "5+ events" and "4+ weeks". Both were dropped: 8 events are listed, and the "weeks" figure has no label. Kept: 900+ members, since 2021.
3. **Founders count.** The home page says three founders; the team page lists four. The prototype follows the team page.
4. **Code Red 3.0** body copy says 2025 while its header says 2026. The prototype uses 2026.
5. **Footer ©** says 2024 on the live site; prototype shows 2026.
6. **Superlatives** ("elite", "leading") were removed to match the brand voice (host, not promoter; no exclamation marks).
7. **Pillar mapping** of events to Fun / Knowledge / Networking is a design proposal. Confirm with the team. Chabeel Langar sits outside the three pillars and is tagged "Seva".
8. **FAQ answers** are paraphrased from the live copy. Replace with the approved final text.
9. **Footer line** "Made in Bengaluru, for every Punjabi" (emoji removed) and the Metamarkups credit are kept from the live site. Confirm both.
10. **Native-reader check** for the Gurmukhi and Kannada texture words.
11. **Login:** the live page has no "forgot password" link. The prototype doesn't add one.

## 9. Assets still needed

- Master logo SVGs (seal, monogram, horizontal lockup), correct colourways.
- Real photography: hero community shot (4:5), 4 gallery photos (3:4), 4 founder portraits (3:4). No stock imagery.
- Final FAQ answers.

---

## 10. Suggested build order

1. Tokens (colour, type, spacing) and font loading.
2. Base elements: buttons, links, eyebrow, form fields, tags.
3. Header and footer (shared by every route).
4. Home. This proves hero, ticker band, pillar block, event card, membership band and ledger rows.
5. Events, then About, Team.
6. Join and Contact (forms): restyle fields only, then confirm submission still works end to end.
7. Login: confirm auth still works.
8. Responsive pass at 1440, 1024, 768, 390.
9. Accessibility pass: keyboard-only walk-through, focus order, contrast, screen-reader labels.
10. Swap in master logos and real photos.

## 11. Acceptance checklist

- [ ] All 7 routes load at the same URLs. Titles, meta and OG tags unchanged.
- [ ] Join form submits and validates exactly as before. Contact form likewise. Login works.
- [ ] Event "View Details" opens the same destination or modal as before.
- [ ] Colours match the token table. No Stone, Champagne or Coral text on Ivory.
- [ ] Instrument Serif, Hanken Grotesk and DM Mono load. Fallbacks defined.
- [ ] No horizontal scroll at 390px.
- [ ] Logos are master files at correct sizes, never recoloured or stretched.
- [ ] Every interactive element is reachable by keyboard and has a visible focus ring.
- [ ] No invented copy, numbers or events. Placeholders replaced with real photos or removed.
- [ ] Lighthouse accessibility ≥ 95 on Home, Events, Join.
