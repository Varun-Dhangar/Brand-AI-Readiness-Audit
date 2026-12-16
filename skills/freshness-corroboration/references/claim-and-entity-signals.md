# Claims and entity signals

## The claim set

These are the facts people actually ask an assistant about a brand. If a site does
not state one of them in extractable text, the assistant answers from somewhere
else, or not at all.

| claim | detected by | why it is on the list |
|---|---|---|
| `what_it_does` | "we are/build/make/help/provide/offer/design/sell …", "is a … company/platform/agency/studio/service/tool" | the single most-asked question about any brand |
| `founding_year` | founded / established / since / started / launched / incorporated, near a 4-digit year | asked constantly; almost never in structured data |
| `location` | headquarters / based in / located in / offices in / HQ | needed to resolve the entity to a place, and for local answers |
| `pricing` | a currency amount, or a number with per month / per year / USD / EUR / GBP / INR | "how much does X cost" |
| `leadership` | CEO / founder / co-founder / managing director / president / chair | ties the brand to named people, which is a strong disambiguator |
| `contact` | an email address or an international phone number | resolves the entity and gives the visitor a next step |
| `scale` | "N customers/clients/users/employees/countries/projects/students" | the credibility claim assistants tend to repeat |

The patterns are intentionally shallow. They are not there to *understand* the
claim — they are there to prove whether a plain statement of it exists anywhere in
the served text. Interpretation is the agent's job, and the extracted snippets are
handed to it as evidence.

A missing claim is reported only for the core four (`what_it_does`,
`founding_year`, `location`, `contact`); the rest inform the agent's extraction
task without generating a finding on their own.

## Pricing pages

A page that presents itself as pricing/plans/packages and contains no currency
amount in its served text gets its own finding. It is one of the most common ways a
brand becomes unanswerable, and it usually has a mundane cause: the price is in an
image, in a table loaded by script, or behind "contact us". The last of those is a
legitimate business choice — but then the page should *say* so in a sentence, which
is still an answer.

## Identity signals

Domains treated as identity references, and what each is worth:

| kind | domains |
|---|---|
| encyclopedic | wikipedia.org |
| knowledge graph | wikidata.org |
| company database | crunchbase.com |
| company profile | linkedin.com |
| code identity | github.com |
| social | x.com, twitter.com, facebook.com, instagram.com, youtube.com |
| maps listing | g.page, maps.google.com |
| reviews | yelp.com, trustpilot.com, g2.com, capterra.com |
| directory | producthunt.com, bbb.org |
| employer profile | glassdoor.com |
| app store | apps.apple.com, play.google.com |

`sameAs` targets count as identity references even when the page never renders them
as visible links — that is precisely what the property is for.

Two findings come out of this:

- **No `sameAs` anywhere.** The site never states which other profiles are the same
  entity. This is the cheapest disambiguation signal in existence: one JSON array.
- **No independent anchor.** No link to an encyclopedic, knowledge-graph or company
  database record. Social profiles alone are weak here — anyone can create them,
  and they carry little weight for entity resolution.

## Brand-name consistency

Candidate names are ranked from Organization/Person JSON-LD `name` (weight 5),
`og:site_name` (3), title suffixes (2) and the homepage title (2). When two
candidates score within 40% of each other, the site is naming itself inconsistently
— a machine matching this site against the rest of the web has to guess which
string is the entity. The finding is gated, because "Northwind Ceramics" and
"Northwind Ceramics Ltd" are one entity, while a brand and a genuinely separate
sub-brand are not, and only judgement separates those cases.

## Freshness signals

- Footer copyright year older than last year (a proxy, and stated as one).
- Article-style pages (a path *below* `/blog`, `/news`, `/press`, … — never a
  section index) with no date in text, `<time>` or structured data.
- A site whose newest date anywhere is three or more years old, gated on the
  content not being a deliberate archive.
