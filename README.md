# Leadership Mentor

**A leadership mentor agent for managers, inspired by the ideas of Simon Sinek and Brené Brown.**

Becoming an Engineering Manager often means facing conversations nobody prepared you for. Leadership Mentor is a small AI agent to think those through with. It merges two thinkers I admire into one voice, always credits them, and points you to where you can read more. The agent imitates the behavior of a really good mentor that asks questions with curiosity before prematurely giving advise, turning into a really good listener that suggests further readings.

> **Status: not open yet.** The beta works on my machine until I host the server and is available on request. You can run the whole thing yourself: see [Run it yourself](#run-it-yourself).

## What a conversation looks like

1. **You describe** a challenge or a decision you are facing.
2. **It asks 3 to 5 questions, one at a time,** to find the real question underneath. Say "just answer" to skip ahead.
3. **You get one recommendation,** with a first step for this week, instead of one answer per thinker.
4. **You can keep asking** to go deeper.

## Ideas stay with their owners

- Recommendations cite a Simon Sinek concept and a Brené Brown concept, with the work each comes from.
- The agent searches the web for sources. A link is shown only if a search in that conversation returned it, so it cannot make one up. That shows a link came from a real search result; whether the page supports the idea is still worth checking yourself.
- Ideas that belong to someone else are credited to that person. Psychological safety, for example, is Amy Edmondson's.
- It is not Simon Sinek or Brené Brown, and neither of them is involved in or endorses this project.

## Privacy

- The conversation is saved in your own browser, and you can delete it there.
- In the beta design, your messages go to Anthropic to write the answers, and searches for sources go to web search.
- The server is designed to record technical numbers, ratings, and a scrambled IP address to limit the beta. It does not store message text.
- Please leave out real names. This is not a replacement for HR, legal or mental-health support.

## Architecture

```
 browser (this website)                         server (src/server.py)     
 +-----------------------------+   messages   +------------------------------------+
 | chat page                   | -----------> | FastAPI                            |
 | conversation saved here,    | <----------- |  - checks: origin, beta limits,    |
 | signed by the server        |  streamed    |    daily spending stop             |
 +-----------------------------+   events     |  - agent loop ----------------+    |
                                              |  - logs (no message text)     |    |
                                              |  - Miro posts (local only) ---|--+ |
                                              +-------------------------------|--|-+
                                                                              v  v
                                                       Claude Messages API,      Miro REST API:
                                                       with tools: web_search,   approved ideas
                                                       ask_clarifying_question,  as sticky notes
                                                       share_recommendation,
                                                       share_ideas
```

**One message, step by step**

1. The page sends your message, together with the saved conversation.
2. The server checks the signature on the conversation and the beta limits.
3. The agent loop calls Claude. Claude decides what to do next: ask a question, search for sources, or share a recommendation.
4. The server runs each tool call through checks in code: the right mode, a valid shape, links that came from a search, the question limits.
5. A refused call goes back to Claude with the reason, so it can correct itself.
6. Text and results stream to the page as they arrive. At the end the server sends back the updated, newly signed conversation, which the page saves.
7. If anything fails, the whole turn is undone, so you can simply send the message again.

### Decisions

**The agent**

- **Messages API with a hand-written loop.** A question has to pause the loop until you answer, which is easy to express in my own loop. Writing it was also the point of the project.
- **Tools for anything the app must show or enforce.** A question, a recommendation and its citations are tool calls with a strict schema, not free text. So the app can check them, lay them out, and let you rate them.
- **Rules in code where they matter.** "3 to 5 questions, one at a time" and "only links from a search" are checked in code. The prompt explains them; the code makes sure.
- **Live web search instead of a fixed reading list.** Answers can point to current and specific pages. The cost is a few cents per search and less predictable quality, so the link check exists.
- **One merged voice, two citations.** Every idea must hold up with both thinkers, which gives the mentor its character and makes the evaluation clear: is it truly one idea, and are both concepts real?
- **History that only grows.** Earlier messages are never changed. A mode switch is a new message instead of a new system prompt. This keeps Claude's saved reasoning valid between turns and makes prompt caching work, which makes later turns faster and cheaper.
- **Claude Opus 5.5 at medium effort.** The most capable model for nuanced advice. Effort is one setting, to be tuned against the evaluation.

**Memory and privacy**

- **The conversation lives in your browser, not on the server.** No login, no database of other people's private conversations, and deleting it is in your hands. The server signs it, so it cannot be edited to bypass the rules. It is signed, not encrypted: you can read your own conversation.
- **No message text in the hosted logs.** The numbers needed to run and improve the agent are enough.
- **Miro posts only what you approve, and only locally.** Nothing reaches Miro until you tick an idea and press the button. The server posts the idea as the agent wrote it, looked up in the signed conversation, so the page cannot send anything else. It uses one token from the owner's Miro account, so it is off in the hosted beta: visitors' ideas would otherwise end up in someone else's Miro.
- **Beta limits without accounts.** A random browser ID and a scrambled IP address count tries. Clearing the browser can get around the first, so a daily spending stop and a limit in the Claude Console are the real protection.

**The website**

- **Plain HTML, CSS and JavaScript.** It is a small page, so a framework would add more than it gives.
- **Nothing from model or web is inserted as HTML.** Text from Claude or a web page is built into the page as text, and links must start with http or https. A strict content security policy blocks everything else.
- **A separate static site.** GitHub Pages serves the page; only the API needs a server. Until there is one, the page says the beta is not open and contacts nobody.

## Evaluation

These evals are a mix of human judgement, using annotations after each run, and automated evaluations. 
Unit tests check the code. Automatic valuations check whether the agent is actually useful and grounded. Its answers vary between runs, so they are measured over many cases, not with one test.

### 1. Merge and grounding (automatic)

- **Cases:** 10 leadership scenarios. 5 are conversations with scripted answers to the clarifying questions; one asks to skip them. 5 use the brainstorm mode.
- **Judge:** a separate Claude call with a fixed rubric and a structured answer. It grades every recommendation or idea on three questions:

| Criterion | Passes when |
|---|---|
| Both referenced | It cites a real concept by each thinker |
| Concepts correct | Both concepts exist, belong to that person, fit the cited book, and are used with their real meaning |
| Truly merged | It is one idea that needs both concepts, not two tips side by side |

- **Score:** the share of ideas that pass all three. Target: 80%. A scenario that ends without an answer counts as a failed idea, so breaking the agent can never raise the score.
- **Checking the judge first:** five known examples, two good and three with planted mistakes (two separate tips, a concept credited to the wrong person, swapped concepts). If the judge misgrades those, its scores mean nothing yet.
- **Reading the result:** every verdict is saved with its reason. Read a sample before trusting a number: the judge is the same family of model as the agent, so it can share its blind spots.

The cycle: check the judge, run one scenario to measure the cost, run all ten, read the failures, change one thing (the prompt, the effort level, a tool description), run again, and compare per criterion. A single run varies, so only trust clear differences.

### 2. Usefulness (people)

Every recommendation and idea has three buttons: *not useful*, *useful*, *sparked something*. The average over time is the measure that matters most, because the automatic evaluation cannot tell whether advice helps a real manager. Below 2.0 means the advice is mostly not landing.

### 3. Link check (every message)

Not a separate run: every message is checked live, and the results are counted (see below). Unit tests separately check that invented links can never reach the page.

**Status:** the evaluation code and its tests are done, but the full automatic evaluation has not been run yet.

## Observability

Every agent run, meaning one message and everything the agent did for it, writes one line of numbers. A summary command turns them into a table:

```
Sessions                            1
Runs (ok / failed / cancelled)      5 / 0 / 0
Avg latency (s)                     10.7
Avg tokens in / out                 13,907 / 549
Searches                            3
Links rejected / removed / missing  0 / 0 / 0
Eval 1 avg score (target 80%)       -
Eval 2 avg rating                   2.00
```

### What is recorded

| Field | Meaning |
|---|---|
| `outcome` | `ok`, `error`, or `cancelled` (the visitor left mid-answer) |
| `mode` | chat or brainstorm |
| `latency_ms` | time from message to finished answer |
| `tokens_used` | new input, output, and input read from or written to the cache |
| `searches` | web searches in this run |
| `link_failures` | links rejected because no search returned them |
| `links_removed` | links still invalid after two corrections, so removed |
| `links_missing` | citations shown without a link |
| `clarifying_questions`, `stickies_generated` | questions asked and ideas shown |
| `stickies_posted`, `miro_board_url` | ideas posted to Miro and where; written on a separate line with `kind: "miro"`, plus `error` if Miro refused |
| `model` | the model that answered |

Locally, the line also contains your message and the questions; that can be turned off. The hosted version never stores message text. It does store ratings, which cost has been spent today, and how many tries each scrambled visitor ID and IP address has used. That last part is deleted after 90 days.

### Making sense of it

| You see | It probably means | Look at |
|---|---|---|
| Latency above about 30 s | Several searches or corrections in one turn | `searches` and `link_failures` in the same line |
| Cache reads near zero after the first message | Something changes the start of every request | the system prompt or tools changing between requests |
| Many `link_failures` | The agent cites pages it never found | the prompt's source rules, search quality |
| `links_removed` above 0 | Even after correction, no link was found | which concepts lack good pages online |
| Many `links_missing` | Search finds little for some concepts | rewording searches, or accepting fewer links |
| Rising `error` outcomes | API problems, limits, or a bug | server log: error type and request ID |
| Many `cancelled` | Answers feel too slow | latency |
| Eval score drops after a change | That change made answers worse | the per-criterion scores and saved verdicts |
| Ratings fall under 2.0 | Advice is not landing, even if grounded | the lowest-rated ideas |

**Cost.** Each run's cost follows from its tokens and searches: about $4 per million new input tokens, $20 per million output tokens, $0.20 per million cache reads, $5 per million cache writes, and $10 per thousand searches (Claude Opus 5.5 rates). In the first tests, a recommendation with searches cost about $0.17, and a follow-up about $0.02.

**Not tracked yet:** content quality per message (that is what the evaluations are for), and traces of each step inside a turn. The next steps would be the API request ID in every line, and OpenTelemetry traces once there is a place to send them.

## Run it yourself

You need macOS or Linux with `python3`, and a Claude API key from [platform.claude.com](https://platform.claude.com). It is billed per use, separately from a Claude subscription, and web search must be enabled for the account.

```sh
git clone https://github.com/karolinkas/leadership.git
cd leadership
cp .env.example .env     # then add your ANTHROPIC_API_KEY and a long random STATE_SECRET
./run app                # http://localhost:4321
```

The first run installs everything, including Python 3.12, inside the project folder. No key yet? `./run demo` shows the interface with canned answers at http://localhost:4399.

### With Docker

If you have [Docker](https://www.docker.com/products/docker-desktop/), you need no Python at all:

```sh
cp .env.example .env     # then add your ANTHROPIC_API_KEY and a long random STATE_SECRET
./run docker             # same as: docker compose up --build. Then open http://localhost:4321
```

`compose.yaml` reads your `.env`, opens the port only to this computer, and keeps the logs in `logs/` just like `./run app`. If `./run app` is already using port 4321, start it with `DOCKER_PORT=4322 ./run docker`. Docker is stricter about `.env` than Python: every comment line must start with `#`. After changing code, `./run docker` rebuilds the image. Stop it with Ctrl+C, or `docker compose down`.

| Command | What it does | Cost |
|---|---|---|
| `./run app` | the mentor, on this computer only | per message |
| `./run docker` | the same, in a Docker container | per message |
| `./run demo` | the interface with canned answers | free |
| `./run test` | unit tests, no network | free |
| `./run eval --check-judge` | checks the evaluation judge on five known answers | small |
| `./run eval --limit 1` | the automatic evaluation on one scenario | measure with this first |
| `./run eval` | the automatic evaluation, all ten scenarios | a few dollars |
| `./run monitor` | the observability summary | free |
| `./run site` | builds the public website into `dist/` | free |
| `./run mcp-miro` | the MCP server for adjusting the Miro board (Claude Code starts it for you) | free |
| `./run grant` | makes an access link for the hosted beta | free |

Running locally, logs stay in `logs/` and include your messages; set `LOG_USER_INPUT=false` in `.env` to leave them out. The brainstorm mode and the 90s look are switched off in `src/web/features.js`. To post brainstorm ideas to Miro, see [Miro (local only)](#miro-local-only).

## Miro (local only)

In brainstorm mode, each idea has a checkbox. Tick the ones worth keeping and press **Post to Miro**: each becomes a sticky note, coloured by kind, in a frame for this conversation on your board. The conversation remembers what is already on the board, so nothing is posted twice.

1. In Miro, go to Settings > Your apps > **Create new app**, give it the scopes `boards:read` and `boards:write`, then **Install app and get OAuth token** into the team that owns your board.
2. In `.env`, set `MIRO_TOKEN` to that token and `MIRO_BOARD_ID` to the part after `/board/` in the board's URL. Restart.
3. Brainstorm mode is hidden by default: set `brainstorm: true` in `src/web/features.js`.

The stickies are written with your token, so they land in your Miro account. That is why this works only when you run the app yourself: in the hosted beta it is switched off, so visitors' ideas never end up in someone else's Miro. Letting each person connect their own Miro account would need sign-in with Miro (OAuth) and encrypted tokens, which is not built.

### Adjusting the board with Claude (MCP)

After posting, you can let Claude rework the board based on how you rated each idea and what notes you wrote. `src/mcp_miro.py` is a small [MCP](https://modelcontextprotocol.io) server with three tools:

| Tool | What it does |
|---|---|
| `board_feedback` | lists the posted stickies with each idea's rating and note (read only) |
| `update_sticky` | rewrites and/or recolours a sticky |
| `delete_sticky` | removes a sticky (Claude is told to ask you first) |

`.mcp.json` registers it for Claude Code: open Claude Code in this folder, approve the `mentor-miro` server, and ask, for example, *"Look at my feedback on the Miro board and make it reflect it: grey out what I found not useful, and sharpen the ideas I noted."* Other MCP clients can start it with `./run mcp-miro`.

- It can only change stickies the mentor posted. Everything else on your board is out of reach.
- Which sticky holds which idea is recorded when you post, so ideas posted before this existed aren't matched.
- Every change is logged to `logs/sessions.jsonl` with `kind: "miro_edit"`.
- It runs on your computer with your `MIRO_TOKEN`, like the rest of the Miro add-on.

## What is in this repository

| Path | What |
|---|---|
| `src/agent.py` | the agent loop: calls Claude, runs tools, enforces the rules, undoes failed turns |
| `src/tools/brainstorm.py` | tool definitions and the link check |
| `src/tools/miro.py` | posts approved ideas to a Miro board as sticky notes |
| `src/mcp_miro.py`, `.mcp.json` | MCP server that lets Claude adjust those stickies based on your feedback |
| `src/models.py` | the exact shapes of questions, recommendations and ideas |
| `src/knowledge/` | the prompts: the mentor's voice, and summaries of both thinkers' concepts |
| `src/server.py` | the web server: streaming, origin checks, beta limits, posting to Miro |
| `src/session.py` | browser memory: signing conversations, ratings and access links, and what is already on Miro |
| `src/usage.py` | beta limits and the daily spending stop |
| `src/evals/` | the automatic evaluation, its scenarios, and the rating log |
| `src/monitor.py`, `src/run_log.py` | observability: run logs and the summary |
| `src/web/` | the chat page: plain HTML, CSS and JavaScript |
| `src/site.py` | builds the public website from `src/web/` |
| `tests/` | unit tests with a scripted stand-in for Claude, so they never call the API |
| `Dockerfile` | the server's container image, used both locally and for hosting |
| `compose.yaml` | runs that image on this computer: `./run docker` |
| `fly.toml` | hosting settings for Fly.io, prepared but not in use |

The website at leadership.inaedera.com is built from this code and lives on the `gh-pages` branch. It uses Hanken Grotesk, under the SIL Open Font License.

## Hosting the beta

Prepared, not running. The page needs the server to be reachable over https.

1. Host the server: `Dockerfile` builds it (the same image `./run docker` runs locally), `fly.toml` has settings for Fly.io. It needs `HOSTED=true`, `STATE_SECRET`, `ANTHROPIC_API_KEY`, `SITE_ORIGIN` and `API_HOST`, and a persistent folder in `DATA_DIR` for the limits.
2. Set a monthly spending limit in the Claude Console. The beta allows one conversation of up to 15 messages per visitor and at most 3 per IP address, and stops at about $5 a day, but a determined visitor can get around the per-person limit.
3. Set `SITE_API` in `.env` to the server's address, run `./run site`, and publish `dist/` to the `gh-pages` branch.

`./run grant --conversations 5 --days 30` makes an access link for someone who asked for more. It uses the same `STATE_SECRET` as the server, can be forwarded, and everyone using it shares its conversations.

## Not built yet

- **Retrieval:** answers grounded in a small library of notes instead of only the prompt and web search.
- **Hosting:** the server is ready for it, but not running anywhere yet.

## Read the originals

- Simon Sinek: *Start With Why* (2009), *Leaders Eat Last* (2014), *The Infinite Game* (2019)
- Brené Brown: *Daring Greatly* (2012), *Dare to Lead* (2018)

## Licence

The code is under the [MIT licence](LICENSE): you may reuse it, as long as you keep the copyright notice. The font, Hanken Grotesk, has its own [SIL Open Font License](src/web/fonts/hanken-grotesk-LICENSE.txt). Simon Sinek's and Brené Brown's ideas remain theirs.

## Contact

Interested in trying it, or in telling me what would help you? [Write to me](https://inaedera.com/pages/contact).
