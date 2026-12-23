# ADR-003 Film Posters

Date: 2026-12-23

## Context

The info screen should show the poster of each film next to its screening, so visitors recognise films at a glance. This has to work without manual work every week.

The ScreenWriter XML only contains a session id and a title per screening: no film id, no images. A poster therefore has to come from another source, matched on session id or title.

Sources that were considered:

* **Filmhuis Den Haag website** (filmhuisdenhaag.nl, Statamic CMS). Every film in the programme has its Dutch release poster (assets named `*_ps_*`, originals of about 1984×2834 in a public S3 bucket). The homepage film cards link every screening with `data-screening-id`, which is the same session id as in the XML, so screenings can be matched exactly. It covers niche, festival and re-release titles because the programme team already uploads them. There is no public API: the Statamic REST/GraphQL endpoints are not enabled, so the HTML has to be read.
* **TMDB.** A good API with broad coverage, but the free licence excludes commercial use without a written agreement, matching is by title only, and Dutch posters or small arthouse titles are often missing.
* **OMDb, fanart.tv and similar.** Title-based too, with the same licensing and coverage questions.
* **ScreenWriter.** The export contains no artwork, and none is documented.

## Decision

Posters are resolved by a small service (`fhdhview/services/posters`) with an ordered list of sources:

1. manual override files in `posters/overrides/<film-key>.*`
2. the Filmhuis website, matched on session id
3. the Filmhuis website, matched on title, allowing noise words such as `en subs` or `digitale restauratie`
4. the film's page on the website, `/films/<film-key>`, through its `og:image`
5. TMDB, only when `TMDB_API_KEY` is set

Lookups run in the background after every XML upload and once an hour for films without a poster, so a film added to the website later still gets its poster. Results are kept per film key in the `filmposter` table, across uploads. Originals are downloaded once, scaled to 600 px high, and served locally from `/posters`, so the display never depends on the internet. Any failure leaves the film with a typographic placeholder, never a broken display.

On the screen the poster sits in the 70×100 Dutch poster format at the height of a row, so 8 screenings still fit on a 1080p display.

### Layouts

Several layouts are available, chosen by the URL of the display, so any of them can be shown without a new release:

* `/info?layout=poster` (v1): the poster in 70×100 format left of each screening.
* `/info?layout=wide` (v2): a very wide (4:1) image right of the screening info, fading in from the left. A wide crop of a portrait poster mostly shows a slice of its text, so this layout uses the film's first landscape still (`*_st_1`) from its page on the website, cached the same way in `posters/stills/`, with manual overrides in `posters/overrides/stills/`. Films without a still show the upper part of their poster (the key art).
* `/info?layout=wide-sharp` (v3): as v2, with hard edges and a light shadow instead of the fade.
* `/info` (v11, the final layout; also `?layout=wide-tight-soft`): as v2, refined on the display: a shorter, eased fade (28% of the still, with no visible left edge), the icons right of the title instead of in their own column and centred on its capitals, the top of the start time level with the title's capitals, the bottom of the end time level with the zaal line, half a row of empty space below a full list, and Zaal 6 without the grey box. (v4–v10 were intermediate steps towards it and have been removed.)

All layouts use the same markup and data: CSS moves the image to the end of the row.

## Consequences

* Reading HTML is fragile: a website redesign can stop new posters from being found. Existing posters stay cached, and the failure shows in the logs.
* Poster artwork is owned by distributors and studios. These are the same promotional posters the cinema already publishes on its own website.

## Future Improvements

* Enable the Statamic REST API (or a small JSON feed) on the website for films and their poster assets, and use it instead of the HTML. This turns the website source into a stable contract.
* Let staff upload or override a poster from the `/admin` page.
* Show the poster on per-theatre-room displays, once those exist (see ADR-001).

## Bundles

The schedule is tested on a PC first. `GET /admin/bundle` there returns one `.zip` with the XML and every image; uploading it to the live server installs exactly what was tested, without depending on the website at that moment. The bundle is checked completely before anything changes, and a forced refresh does not replace its images.
