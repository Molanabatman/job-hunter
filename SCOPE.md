# Scope: phase 2, zero budget

Status: **approved by the owner.** The first version was approved on 19 Dec 2026. Project hunting, the Upwork lane and the shop windows (gigs) were added and approved on 20 Dec 2026. `SPEC.md` section 9 and `STATUS.md` follow this file. Where this file and `SPEC.md` differ, this file wins.

This scope comes from three research rounds on 19 and 20 Dec 2026. The reports stay private on the owner's PC. The M9 check passed on 19 Dec: a test-mode email with the CV attached reached the owner's inbox.

## 1. Goals

1. **Remote jobs the owner can be hired for from Pakistan.** LinkedIn comes first.
2. **Freelance project leads of every development kind:** websites, frontend, backend, full stack, apps, CRM and HRMS systems, automation (n8n, Make, Zapier), AI automation and agents, generative AI apps, AI video generation, SEO. For each request the system:
   - checks that it is a real paying client;
   - finds the open way to reach them;
   - researches the business;
   - drafts a short first message;
   - alerts the owner's phone.

   The owner edits the message and sends it by hand.
3. **Shop windows (gigs).** Fiverr gigs, an Upwork profile with Project Catalog listings, and a LinkedIn Service Page, so clients can also come to the owner. The system drafts the listings and the owner posts them.
4. **Emailing employers stays as built** (M8 and M9). Real sending starts only when the owner says "go live". The daily cap will be 50 (owner's decision, 19 Dec).

How we judge it after two weeks of running:

| Measure | Target |
|---|---|
| LinkedIn job freshness | On the dashboard within 30 minutes of posting, while the laptop is on |
| Project requests found | About 50 real client requests a week on the Projects page, not counting Upwork. This is a research estimate from one mid-December week, and it means "seen", not "won" |
| Project alerts | At least 1 in 5 phone alerts is a real client who wants to pay for a build |
| Alert volume | About 5 project alerts a day at most; the rest wait on the dashboard |
| Reply speed | For an alerted lead, the owner's reply goes out within the first hour |
| Upwork | Every post that fits is checked for an open route. The log shows how many had one and how many answered |
| Learning | Every alert, reply and result is logged, so after a month the log shows which source pays |
| LinkedIn account | No warnings, no restrictions |
| Money | $0 spent |

## 2. Ground rules

**Budget: $0 a month.** Allowed: free tiers that renew, open-source software, free trials of 2 months or more, the owner's AWS credit ($100 on the free plan, which ends after 6 months; never upgrade the account to Paid), and Apify's free credit.

**The owner's LinkedIn account must never be at risk.** These rules are hard:

- Nothing logs in as the owner. No LinkedIn cookies or session are used anywhere.
- The owner's Chrome extension stays as it is: it acts only when the owner clicks. No automatic capture of feed posts.
- Nothing sends a message, connection request, comment, bid or application by itself, on any site. The owner always replies by hand.
- The home worker (section 3) visits LinkedIn logged out, like any visitor. It waits 12 to 20 seconds between requests, stops the round at the first block, and waits longer after each block.

**Other rules:**

- Use only access a site openly offers (public pages, official feeds and APIs, email alerts), or a third-party service such as Apify that reads the site on its own servers. No tricks to get past bot checks: no disguising requests, no Cloudflare solvers.
- Reddit, Facebook, the forums and the marketplaces are read only. Nothing logs in as the owner on any of them. The owner replies from their own accounts.
- The owner's inbox stays clean. Alert emails skip the inbox and go to a "Job Alerts" label, and the collector reads only that label.
- Rank, don't flood. A phone alert goes out only for the best leads; everything else waits on the dashboard.
- **Messages.** The system drafts; the owner edits and sends. A draft states only true facts taken from the owner's own projects file. One message per lead, and no follow-up unless they answer.
- **Research is about the business, not the person.** The post itself, the business the post names, that business's own public pages, and the poster's other recent posts about the same problem on that platform. Nothing about personal life, family, home, photos or personal accounts.
- **Reaching a poster.** The system uses what the poster wrote: the reply route they gave, or the business they named. For a named business it reads that business's own public pages to find its public contact route. It never guesses an address. It does not work out who a person is from clues such as reviews, job history or writing style. It does not use people-search or email-finder services, and it keeps no personal details.
- **The Upwork lane (owner's decision, 20 Dec).** Only for businesses that name themselves in their own post. Section 4 has the limits.

## 3. What runs where

| Part | Runs on | How often | Expected (estimates) |
|---|---|---|---|
| **Home worker: LinkedIn job search** ("Pakistan" + Remote, plus 2 or 3 keyword searches) | Owner's laptop, Windows Task Scheduler, in the background | Every 10 to 15 minutes while the laptop is on | Developer jobs 10 to 30 minutes old |
| Main collector: current job boards and new free sources | GitHub Actions, as now | Every 5 minutes, each source on its own interval | As today, plus the new sources in section 4 |
| Forum watcher: n8n Jobs, Make Hire Help, WordPress jobs | GitHub Actions | Every 15 minutes | 5 to 7 real requests a week |
| Reddit watcher: hiring subreddits and search phrases | Apify's free Reddit reader, started by the collector | The best boards about every 30 minutes, the rest every few hours; the exact pace is set at build time to fit the free credit | 12 to 20 requests a week the owner can answer |
| Marketplace feeds: Freelancer.com's official API, PeoplePerHour's official feed | GitHub Actions | Every 5 to 15 minutes | Hundreds of projects a week; only the best few are alerted, because free replies are 6 and 15 a month |
| LinkedIn post watcher (projects and hiring posts) | Apify's LinkedIn post search, started by the collector | Every 15 minutes, only posts newer than the last check | Up to about 80 posts a day; a few real requests |
| Facebook group watcher: three public groups | An Apify reader that needs no login, started by the collector | 4 times a day | About 32 requests a week, mostly small and crowded |
| Upwork watcher | An Apify reader of a public Upwork index that needs no login, started by the collector | About every 20 minutes | About 240 posts a day before filters; about 1 in 6 names its business |
| Business lookup | GitHub Actions, inside the collector | Once for each lead that names a business | Reads up to 5 public pages of the business's own site; one free web search when the post gives only a name |
| Gmail alert reader | GitHub Actions | Every 15 to 30 minutes | Daily LinkedIn, Wellfound and Rozee alert emails, F5Bot Reddit alerts, and Fiverr, Upwork and Freelancer.com emails (job digests, messages, orders) |
| AI checks, business briefs and first-message drafts | Free AI providers in a chain, AWS Bedrock last | Every new item, in batches | Several hundred checks a day, free |
| Phone alerts | ntfy, a free push app; Chrome web push from the dashboard and Gmail as backups | As found | The top leads only |
| Dashboard | Vercel, as now | | New Projects page |

**Phone alerts.** The first plan used a Telegram bot. Telegram does not answer from the owner's connection (tested 20 Dec; a public measurement project reports it blocked in Pakistan since Dec 2023). ntfy answered from the same connection, so it is the first choice. It gets one test on the owner's phone before anything is built on it. An alert holds the lead's title, its source and a link to the dashboard, and nothing about the owner. The alert address is a long random secret kept with the other secrets.

**Home worker details:**

- It runs in the background. It uses almost no processor, about 50 to 100 MB of memory while it runs (about a minute), and roughly 100 to 200 MB of internet a day (estimate).
- It restarts by itself: Task Scheduler starts it at log-on and after waking from sleep, and runs a missed check as soon as the laptop is back.
- It writes jobs straight to Supabase and reports a heartbeat. The Health page shows when it was last seen.
- If the laptop is off for more than 2 hours, the cloud collector may run a small Apify LinkedIn jobs search instead (about $1 to $2 a month, within free credit).
- A closed lid sleeps the laptop and pauses the worker. To keep it running with the lid closed, set "When I close the lid: Do nothing" for when it is plugged in.

**Apify free credit, by account.** The monthly limits were read from each account on 20 Dec.

| Account | Limit a month | Pays for | About |
|---|---|---|---|
| Live collector's account | $10 | LinkedIn post watcher; Upwork watcher | $5 and $3 to $4 |
| Second account | $5 | Reddit watcher | $4 |
| Third account | $5 | Facebook group watcher; LinkedIn jobs fallback when the laptop is off; tests | $4 to $5 |

Before the Upwork watcher is built, confirm that the live account's whole $10 is free credit. If only $5 is, the Upwork watcher runs less often and shares the third account. Every watcher has its own hard monthly cap and stops for the month when it reaches it.

## 4. Sources

### Job sources

| Source | Decision | What changes |
|---|---|---|
| LinkedIn jobs from GitHub | **Move** to the home worker | Switch off the GitHub LinkedIn source once the pilot passes (M18) |
| LinkedIn job-alert emails | **Add** | Owner sets up to 20 alerts; the Gmail reader parses them |
| Indeed, Himalayas, Jobicy, Greenhouse, Lever, Ashby | **Keep** | None |
| We Work Remotely | **Keep, fix** | Read the missing category feeds; check "Anywhere in the World" against the feed's country field and location line |
| Hacker News "Who is hiring" | **Keep, fix** | Read the monthly thread on the 1st to 3rd, re-check for 2 weeks; look for worldwide only in each post's first line |
| Glassdoor | **Switch on** | Built and free (JobSpy); measure for a week |
| Remotive, Working Nomads, Remote OK | **Drop** | Switch off |
| Workable job search | **Add** | Free public search, Pakistan + remote, last 30 days only |
| Remote Rocketship (Pakistan pages) | **Add, after reading its terms** | 2 to 4 times a day; first 20 jobs per page |
| Google Jobs data | **Add** | Free API tiers (JSearch / OpenWeb Ninja about 200 calls a month each, SerpApi 250 a month): a fixed daily quota of about 28 calls |
| TheirStack | **Add, small** | Free 350 jobs a month |
| Wellfound, Rozee.pk | **Add as email alerts** | No scraping |
| Jobgether, Bluesky, Mastodon, HN freelancer thread | **Skip** | Scam-like reposts, or no real requests in samples |
| hiring.cafe, YC jobs, talent networks (Andela, Crossover, Toptal, Turing) | **By hand** | No free data link; the networks need a profile |
| Arbeitnow | **Check later** | 19 saved from 3,470 seen in a week |

**Filter changes for remote jobs:**

- Rank higher when a job says worldwide, APAC, Asia, EMEA, "distributed", contractor, or names a time-zone overlap.
- Drop jobs that require US (or other) work authorization or citizenship.
- Allow contract and part-time roles. Don't drop a post just because it states no years of experience.
- Keep everything else in `SPEC.md` section 4.

### Project lead sources

The numbers are real client requests seen in one mid-December week. No source measured how many turn into paid work.

| Source | Decision | Requests a week | Free replies | Notes |
|---|---|---|---|---|
| Tool forums: n8n Jobs, Make Hire Help, jobs.wordpress.net (Airtable and Bubble optional) | **Add** (M14) | 5 to 7 | No cap | Open feeds. The poster gives an email, a form or a message route. One hand-made account per forum. |
| Reddit hiring subreddits and six search phrases | **Add** (M14) | 12 to 20 the owner can answer | No cap; new accounts are limited | r/FreelanceIndia, r/developers_hire, r/hiringpakistan, r/DevsForHire, r/AppDevelopers, r/wordpressjobs, r/VideoEditingJobs, r/VideoEditor_forhire, r/ForHireFreelance, r/slavelabour and a few smaller ones. r/n8n, r/automation and r/forhire gave no development projects in the sample week, so the phrases cover them. First replies land in about 5 minutes. F5Bot emails stay as the backup. |
| Freelancer.com | **Add** (M16) | About 500 pass a hard filter | 6 bids a month | Official API. Filter: hard currency, $250 or more, under 30 minutes old, few bids. Alert only the best. |
| PeoplePerHour | **Add** (M16) | About 30 | 15 proposals a month | Official feed. Mostly UK clients. |
| LinkedIn posts | **Add** (M16) | A few; set by the phrase test | Comments are free | Apify post search with tight "buyer" phrases, tested first. |
| Public Facebook groups (three) | **Add** (M16) | About 32 (range 14 to 74) | No cap | 97% of posts are noise, budgets are small, and each request gets about 20 comments. The reader never touches the owner's account. |
| Upwork | **Add, with outside contact** (M17; owner's decision, 20 Dec) | About 1,600 posts before filters; about 1 in 6 names its business | Outside contact costs nothing; a proposal costs about $2 to $4.50 | The Upwork lane, below. |
| Fiverr | **Shop window only** (M15) | Nothing to read | | Fiverr has no list of client requests. Its AI passes jobs in private to sellers with past Fiverr orders. The system drafts the gigs (section 5). |
| Private Facebook groups | **Test** (M19) | Unknown | | Only through Facebook's own "All posts" emails for groups the owner has joined, read by the Gmail reader. One-day test first. |
| Telegram, Discord, Slack, WhatsApp | **By hand** | | | Telegram does not answer from the owner's connection. The others do not allow a program to read them. |
| X (Twitter) | **Stays off** | | | No free reading since Feb 2026; tests found 0 to 1 real requests a day. |
| Tool and founder subreddits, Craigslist, Gumtree, OLX, Bark, expert directories | **Skip** | | | No paid requests in samples, terms that forbid reading, or not free. |

### The Upwork lane (owner's decision, 20 Dec)

The owner will not buy Connects and wants every fitting Upwork post tried. The lane works like this:

1. **Watch.** A third-party index lists new posts about 4 minutes after they go up, for about $0.90 per 1,000 posts. The watcher asks only for the owner's kinds of work, about every 20 minutes, under a hard cap of $3 to $4 a month. A short test tightens the filters until the cost fits.
2. **Check.** The AI lead check (section 5), plus the facts the post shows about the client: payment verified, has hired before, and a budget floor. In the sample, 18% of clients were unverified and 42% had never hired.
3. **Find an open route,** in this order:
   - **Named business.** About 1 post in 6 names its business, and about 1 in 20 gives its website. The system finds the business's own site and reads its public contact route: a contact page, a contact form, a business email address the site publishes, or the business pages the site links to.
   - **Same request elsewhere.** The system looks for the same request posted openly on another site: first among the leads it already holds, then with one free web search on a phrase from the post. Only a page where the same request is posted openly, with its own reply route, counts.
   - **No open route.** The lead is marked "bid only". It shows the applicant count, so the owner can spend free Connects on the best ones. A "bid only" lead never raises a phone alert.
4. **Research and draft.** As for any lead (section 5). The message is an email or a contact-form note of 40 to 100 words. It says truthfully that the owner saw their post asking for this work.
5. **Send.** The owner sends it by hand. The limits: 5 outside contacts a day, one message per business, and no follow-up unless they answer.
6. **Log.** Every try and its result go into the outcome log. After a month the log shows whether the lane pays.

**What to expect.** A few outside contacts a day. Posts that named their business came from better clients in the sample (91% payment verified, median past spend about $5,100). Cold messages to businesses get about 0.5% to 5% replies, so a few replies a month is a fair guess. Nobody has measured this route.

**What the lane does not do.** When a post names no business and the same request is not posted anywhere else, the lane stops at "bid only". It does not work out who the client is (section 2).

**Free ways in on Upwork itself, by hand:** a full profile so clients send invites, Project Catalog listings (they need no Connects), and the free Connects a new account gets, spent on the best "bid only" leads.

## 5. Project leads

- **One place for leads:** a new Projects page on the dashboard. Each lead shows the source, age, budget if stated, a one-line summary, the route to reach the poster, the business brief, the draft message, and "Copy message" and "Open post" buttons. Statuses: new, replied, skipped, won, lost.
- **Route labels.** Each lead says how it can be answered: reply on the post, direct message, email or form the poster gave, free bid, outside contact (Upwork), or bid only.
- **AI checks for each post:** is this a client who wants to pay for a build (not a freelancer advertising, not an agency pitch, not a staff job)? Does it fit the kinds of work in goal 2? Scam or copy-paste signs? Budget and deadline? Limits such as "India only" or "US only"?
- **Business brief.** When a post names or links its business, the system reads up to 5 public pages of that business's own site, once, and follows the site's robots.txt. The brief says:
  - what the business sells and to whom;
  - what the site is built with, as far as the pages show;
  - its speed and mobile scores from Google's free PageSpeed tool;
  - one or two visible problems that relate to the request;
  - the public contact route.

  Every line links to the page it came from. Nothing personal (section 2).
- **First-message draft.** For each lead above the threshold the system writes 40 to 100 plain words:
  1. The first line names their problem in their own words and adds one useful point or question. The system offers two different first lines to pick from.
  2. One matching real project with one link, from the owner's projects file.
  3. A plan of two or three steps, or one easy question.
  4. Price and time, where the place expects them.

  No greeting lines, no skill lists, no claim that is not in the projects file. Each fact in the draft carries a tag saying where it came from. The owner rewrites the first two lines and sends it. Research found that clients bin replies that sound like AI, and that hand-edited replies do better.
- **The owner's projects file.** A private file, never in this repo, that lists real projects with a link, the stack, what was built, a price range and a delivery time. A local script loads it into the database, the same way as the email templates. The draft step takes every claim about the owner from it.
- **Shop windows (gigs).** Fiverr has nothing to read, so the way in is to be found.
  - The system writes a gig kit from the projects file. For each of up to four Fiverr gigs (the limit for a new seller) it gives a title, search keywords, a description, three packages with price and delivery time, and answers to common questions. It picks the kinds of work that show up most in the collected leads.
  - The same kit gives the Upwork profile text, Project Catalog listings and a LinkedIn Service Page.
  - The owner opens the accounts and posts the listings by hand.
  - Emails from Fiverr, Upwork and Freelancer.com about messages and orders become phone alerts through the Gmail reader (M19). Fiverr's AI can ask for a reply within hours, and it is not in Fiverr's phone apps yet.
  - Expect this to be slow. Fiverr's buyers fell by a quarter in a year, new sellers report weeks without an order, and many first messages are bots or phishing.
- **Phone alert** only when a lead scores above a threshold, with a target of about 5 a day. The rest wait on the page, plus one daily summary.
- **Outcome log.** Every alert, reply and result is saved. After a month the log ranks the sources and replaces the research estimates.
- **Reddit:** the owner keeps using their Reddit account so it has age and comment karma. r/forhire hides replies from accounts under 20 days old, 6 in 10 client posts ask for a direct message, and Reddit limits chats from new accounts.
- **Reddit's shutdown:** Reddit closes its public API in stages from January to March 2027 and is testing a login wall. If Apify's Reddit reader breaks, F5Bot emails stay as the backup. Check again in January 2027.

## 6. Milestones

Each milestone ends with a check the owner can do. The next starts only after the owner says the check passed.

On 20 Dec the owner decided that nothing is released until project hunting is built, so M13 to M17 go live together. Until then:

- each finished milestone is committed on a local branch and nothing is pushed;
- checks run on the laptop: live sources are read with nothing saved, and the dashboard shows made-up data.

| # | Milestone | What gets built | Owner does | How to check |
|---|---|---|---|---|
| M13 | Finish pending work | Done locally on 19 Dec: paste-intake form removed, migration 6 ready, Remotive, Working Nomads and Remote OK off, Glassdoor on, daily cap to 50 | | Released with M14 to M17 |
| M14 | Project hunting core | Projects page with route labels; AI lead check for every kind of development project; phone alerts through ntfy and a daily summary; outcome log; first sources: tool forums and Reddit | Install the ntfy app (steps given at build time); keep using the Reddit account; make accounts by hand on the n8n and Make forums | On the laptop: a test alert reaches the phone; a live read of the forums and Reddit lists real requests; the Projects page works with made-up data |
| M15 | First-message drafts and the gig kit | The projects file format and its loader; the business brief; a draft with source tags and two first lines for each good lead; Copy and Open buttons; the gig kit for Fiverr, Upwork and LinkedIn | Fill in the projects file; open a Fiverr seller account and post the gigs | Read 10 drafts made for real posts: each is specific to its post, uses only true facts and reads like a person wrote it. Read the gig kit: every claim is true |
| M16 | More lead sources | Freelancer.com API with the hard filter; PeoplePerHour feed; LinkedIn post search (first a test of 6 to 8 phrases, about $0.20 of free credit); three public Facebook groups | Approve the phrases and the expected Apify cost; open free Freelancer.com and PeoplePerHour accounts | A live read of each source lists real requests; costs stay inside the free credit |
| M17 | The Upwork lane | Upwork watcher with its client checks and hard monthly cap; named-business finder; public contact lookup; same-request match; "bid only" list; the daily limit of 5; email and contact-form drafts | Approve the expected Apify cost before the first run; sign up for a free search key if the build needs one | A two-day live read with nothing saved: the cost fits the cap; of 20 posts marked "named business", at least 15 show the right business and a working public contact route; 5 drafts read well |
| Release | M13 to M17 go live together | Apply the migrations; add the new secrets; set the source switches and the daily cap; push the collector; deploy the dashboard | Approve the release; add the new secrets where the build session says | Tests pass; the dashboard shows real leads and drafts; a real alert reaches the phone; Health shows every new source. One week later: count the alerts that were real paying clients |
| M18 | Home LinkedIn worker | The worker, its Task Scheduler setup (auto-resume), block handling, heartbeat on Health, the Apify fallback when the laptop is off | Keep the laptop on and plugged in for 48 hours | A 48-hour log: under 20% of requests blocked, blocks clear within minutes, fresh jobs on the dashboard; a restart and a sleep-wake both resume by themselves |
| M19 | Gmail alert reader | Reads only the "Job Alerts" label, read-only, from a fixed list of senders; parses LinkedIn alerts first, then Wellfound, Rozee, F5Bot and the Fiverr, Upwork and Freelancer.com emails (job digests, messages, orders); the Facebook "All posts" email test | Create the label and filters; set up the alerts | The inbox looks the same as before; jobs from alert emails appear on the dashboard; a marketplace inbox email becomes a phone alert |
| M20 | New and fixed job sources | WWR and HN fixes; Workable; Remote Rocketship; Google Jobs APIs; TheirStack; the remote-filter changes; database clean-up so Supabase stays under its 500 MB limit | Sign up for the free API keys (no card) | One day: new jobs, duplicates and jobs open to Pakistan, per source |
| M21 | Optional extras | AWS Bedrock as the last AI fallback; one 10-request LinkedIn test from AWS | Decide per item; turn on Bedrock model access | Per item |
| M22 | Company boards at scale (added 22 Dec, built before M19) | Five more board systems (Workable, SmartRecruiters, Recruitee, Breezy, Teamtailor); the boards of an open public list (about 41,600); a poll time for each board; a polite pace for each board system | | A laptop pilot of the full list: boards read a run, boards gone, refusals, jobs a day that pass the rules |
| M23 | Open to Pakistan (added 22 Dec, built before M19) | Reading of regions and time-zone ranges; the AI step answers "can a person living in Pakistan be hired?"; such jobs rank first; region-locked jobs hidden unless asked for; "AI trainer" and teaching titles dropped | | After the release: 20 jobs marked open to Pakistan, checked by hand |
| M24 | Fit score (added 22 Dec) | The AI step lists the skills a post asks for and its stated pay; code scores them against the owner's private skills profile; the card shows score, stack, missing skills and pay; a fit filter and a search box | The owner checks the profile file | After the release: 10 cards checked against their posts |
| M25 | Health alerts (added 22 Dec) | A failing source, a source that finds nothing, a silent home worker or no new job for 12 hours goes to the phone through ntfy, once per problem | The ntfy app (M14) | The M14 phone test |
| Last | Go live and CVs | Correct the six CVs; re-upload; go live | Say "go live" | First real emails go out within the cap |

**M17 builds on a free web search.** It is needed when a post gives a business name with no website, and for the same-request match. The route is picked and tested at the start of M17. Candidates: the Google Search tool in Gemini's free tier, and the free tiers of Tavily and Brave Search. If none is free, the lane uses only posts that give a website, and matches only against leads the system already holds.

## 7. Owner's to-do list (all free)

- Install the ntfy app on the phone and do the one test (M14).
- Keep using the Reddit account, so it has age and comment karma.
- Make accounts by hand on the n8n and Make forums (M14), and free accounts on Freelancer.com and PeoplePerHour (M16).
- Fill in the projects file: real projects with links, stack, price range and delivery time (M15).
- Open a Fiverr seller account and post up to four gigs from the gig kit (M15). Never open a file or link in a Fiverr message that claims an order was placed: real orders show on Fiverr's own Orders page.
- By hand: an Upwork profile with Project Catalog listings, and a LinkedIn Service Page, from the same kit.
- Approve the expected Apify cost before each new reader's first run (M14, M16, M17).
- If the build asks for them: a free Google PageSpeed key (M15) and a free web-search key (M17).
- Before the release: add the new secrets to GitHub and Vercel as the build session lists them (the ntfy address, the keys of the second and third Apify accounts, any new API key).
- Keep the laptop plugged in, and set "When I close the lid: Do nothing" if it should run with the lid closed (M18).
- Create the Gmail "Job Alerts" label and filters (M19).
- Set up to 20 LinkedIn job alerts, plus Wellfound and Rozee alerts, and F5Bot alerts for the hiring subreddits (M19). Switch one private Facebook group to "All posts" emails for a day, as a test.
- Sign up for the free API keys: RapidAPI (JSearch / OpenWeb Ninja), SerpApi, TheirStack (M20).
- Later: turn on Bedrock model access in AWS (M21), and set a reminder at month 5 of the AWS free plan.

## 8. Out of scope

- Logging in to LinkedIn, Facebook, Upwork, Fiverr or any other site as the owner, or automatic capture from the owner's feed.
- Sending messages, connection requests, comments, bids or applications automatically, on any site.
- Working out who a person is when the post names no business, people-search and email-finder services, guessing addresses, and collecting personal details about a poster.
- Getting past bot checks (Rozee.pk's Cloudflare page, disguised requests to Reddit).
- Reading Discord, Slack, WhatsApp or Telegram groups by program, and reading private Facebook groups.
- X, until it has a free way to read.
- Paid plans of any kind, including Upwork Connects and marketplace bid packs.
- M12 (reading the inbox for replies and bounces), unless the owner says yes. The Gmail reader in M19 reads alert emails only.

## 9. Risks

| Risk | What we do |
|---|---|
| LinkedIn throttles the home connection; the owner sees "are you human?" checks while browsing | Slow pace, stop at the first block, wait longer each time; the 48-hour pilot first |
| The laptop is off (power cuts, sleep) | Auto-resume; Apify fallback; alert emails as a backup |
| Reddit closes up in early 2027, or a reader stops working | Health warns when Reddit returns nothing for a day; F5Bot emails as the backup; re-check in January 2027 |
| Facebook groups and Upwork give no open feed | The readers run on Apify's servers and never use the owner's accounts; both sources have their own switch |
| An outside message reads as spam | It goes to a business contact route only, answers a request the business posted, comes from the owner by name, and is sent once |
| Fake or copy-pasted "client" posts | The AI check looks for scam and copy-paste signs; duplicates are merged |
| Drafts sound like AI and get ignored | Short drafts from true facts only; the owner rewrites the first two lines |
| ntfy stops working or gets blocked | Chrome web push and Gmail as backups |
| Free tiers change or stop | Several providers in a chain; Health warns when a source returns nothing for several runs |
| AWS free plan ends after 6 months | Nothing vital on AWS; never upgrade to Paid |
| Supabase's free 500 MB database fills up | Prune old rows; store only what is needed |
| A site's terms forbid automated reading | Read the terms before adding a source; use email alerts where scraping is banned |

## 10. Open questions

- After the M16 phrase test: which LinkedIn phrases to keep.
- After a month of the Upwork lane: keep it, change it or switch it off, from the outcome log.
- M12: build it or not.
- When to go live.
