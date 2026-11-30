# shelterbeds
A web app that lets caseworkers find and reserve open emergency shelter beds in real time, replacing phone calls with eligibility matching, instant holds, and automatic expiration.

## AI intake ("Find a bed")

`/intake/` lets someone type or speak what they need in any language, e.g.
"Necesito refugio y tengo un perro pequeño". Claude translates it, extracts the
needs (pets, household, gender, age, accessibility, safety concerns) and writes a
reply in the person's language. Matching against real bed counts and distance is
done in plain Python (`app/intake/matching.py`), so the AI never invents shelters.

- **Location:** taken from the browser's geolocation API, used only to sort by
  distance, never stored and never sent to the AI.
- **Voice:** uses the browser's Web Speech API (Chrome, Edge, Safari; not Firefox).
- **Setup:** set `ANTHROPIC_API_KEY` (locally in `.env`, in production as a GitHub
  secret). Without it the page tells people to browse beds instead.
- **Data:** staff can set a shelter's pet policy and map position on its edit page.
  Shelters without a position use their city centre (shown as "~" distance).
