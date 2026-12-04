# City + locality research prompt

Paste into a normal Claude chat (web research on). One state per run.
Replace `<STATE>` in the first line. Output is one downloadable `.yaml`
file per state, in the exact shape of this repo's `config.yaml`.

Load the result with `python -m scripts.import_places <file>` (see below) —
do not hand-edit `config.yaml`; `cockpit/places.py` is its only writer.

---

```
Research the state of <STATE>, India, and give me a ranked list of every city
worth cold-prospecting in it, with the commercial localities inside each one.

## What I'm doing with this

I run a one-person web-design agency. I scrape Google Maps city by city,
locality by locality, for these ten business types:

  Dental Clinics, Dermatology Clinics, Physiotherapy Clinics, Salons & Spas,
  Makeup Studios, Gyms, Wedding Photographers, Event Planners, Decorators,
  Banquet Halls

Each locality you give me becomes a literal Google Maps search string:
"Dental Clinics in <locality>, <city>". So a locality is only useful if it is
(a) a real, searchable place name on Google Maps, and (b) somewhere those ten
kinds of business physically sit.

I am going for volume — I want the full state, not a shortlist.

## The city list

- Give me 50–100 cities. Cover the state properly: every Tier 1 and Tier 2
  city, plus every Tier 3 city and district headquarters with enough of the
  ten categories above to fill a call sheet. If the state genuinely has fewer
  than 50 such places, give me all of them and say so — don't pad it with
  villages that have two salons.
- Rank them best-first, by how worth scraping they are for me. Weigh:
  business density in those ten categories, population and disposable income,
  wedding-market size (four of my ten categories are wedding-adjacent), and
  how likely those businesses are to still have no website or only a Facebook
  page. A city with 400 clinics that all have websites already ranks below a
  city with 150 that mostly don't.
- Every city gets a trailing YAML comment: tier, rough population, and a
  three-to-six-word reason. Example:
  `- Nashik              # T2 · ~1.5M · wine + wedding hub, thin web presence`

## The localities

- 12–20 per city. Commercial only: main bazaars and market roads, high
  streets, mall roads, hospital and clinic belts, the college/PG belt, the
  known salon-and-gym neighbourhoods, the wedding-services street if the city
  has one. A locality with 15 dental clinics beats a bigger one with 2.
- Skip pure-residential colonies, industrial estates, and outlying villages.
  They cost a Google search each and return nothing.
- Every locality must belong to the city it is listed under. Do not put a
  neighbouring town or a suburb of a different city in someone else's list —
  that makes Google return businesses I am not calling.
- Use the spelling Google Maps itself uses (English/roman script), because
  that string is the search term. No Devanagari, no alternative spellings in
  brackets.

## Name rules (these are validated on import — a violation is rejected)

- Letters, digits, spaces, and only these punctuation marks: . , ' & ( ) -
- 60 characters or fewer.
- No state name folded into a city name ("Aurangabad", never
  "Aurangabad, Maharashtra").

## Metro-overlap warning I need

My scraper drops a listing from city X's sheet when the address names a
different city that is also on my list. Nothing is lost — the lead lands on
that other city's sheet instead — but I need to know where it will happen.

So: at the top of the file, in comments, list the clusters in this state where
cities sit inside each other's metro area and their leads will shuffle between
sheets. Note which city each suburb's leads will end up under. Names where one
contains the other (Mumbai / Navi Mumbai) are unaffected — skip those.

## Output

Write the whole thing to ONE downloadable file named `<state-slug>.yaml`.
Nothing else in the file — no prose outside comments, no markdown fences.
It must be valid YAML in exactly this shape and indentation:

```yaml
# <STATE> — <N> cities, researched <date>
#
# Metro-overlap clusters:
#   Mumbai / Thane / Kalyan-Dombivli — Thane-addressed leads land on Thane's
#     sheet, not Mumbai's.
#   ...

cities:
  - Mumbai                # T1 · ~12.5M · huge market, heavy agency competition
  - Nashik                # T2 · ~1.5M · wine + wedding hub, thin web presence
  - ...

localities:
  Mumbai:
    - Andheri West
    - Bandra West
    - ...

  Nashik:
    - College Road
    - ...

states:
  Mumbai: Maharashtra
  Nashik: Maharashtra
  ...
```

Rules for that file:
- `states:` must repeat EVERY city in `cities:`, mapped to the canonical
  state name exactly as written in the list below. Same order as `cities:`.
- Two-space indent for list items under `cities:`, four for localities under a
  city. One blank line between cities in the `localities:` block.
- Canonical state spellings: Andhra Pradesh, Arunachal Pradesh, Assam, Bihar,
  Chhattisgarh, Goa, Gujarat, Haryana, Himachal Pradesh, Jharkhand, Karnataka,
  Kerala, Madhya Pradesh, Maharashtra, Manipur, Meghalaya, Mizoram, Nagaland,
  Odisha, Punjab, Rajasthan, Sikkim, Tamil Nadu, Telangana, Tripura, Uttar
  Pradesh, Uttarakhand, West Bengal, Andaman and Nicobar Islands, Chandigarh,
  Dadra and Nagar Haveli and Daman and Diu, Delhi, Jammu and Kashmir, Ladakh,
  Lakshadweep, Puducherry.

## Accuracy

Search the web. Do not invent locality names — a locality that isn't a real
Google Maps place name is a wasted search and a hole in my coverage. If you
are unsure a locality is commercial, leave it out; a short honest list beats a
padded one. After the file, tell me in chat which cities you had the least
confidence about and why.
```
