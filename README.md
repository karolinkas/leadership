# Leadership

**A leadership mentor for Engineering Managers, inspired by the ideas of Simon Sinek and Brené Brown.**

Becoming an Engineering Manager often means facing conversations nobody prepared you for. Leadership is a small AI agent to think those through with. It merges two thinkers I admire into one voice, always credits them, and points you to where you can read more.

> **Status: not open yet.** The beta works on my computer. The public page is a preview until I host the server behind it.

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

## How it works

```
this website  -->  server with the agent  -->  Claude, with web search
 (GitHub Pages)     (not in this repository)
```

The agent runs on the Claude Messages API with tool use. It has tools to ask a question, search, and share a recommendation, and code checks what it may do: how many questions it asks, which links it shows, and how much it may spend. I built it as a project to learn agentic tool use, unit testing, monitoring and LLM evals.

## What is in this repository

Only the built website. Some features in the code, such as a brainstorm mode and a 90s messenger look, are switched off for now.

| Path | What |
|---|---|
| `index.html` | the page |
| `static/app.js` | the chat: streaming, browser memory, ratings |
| `static/style.css` | the design |
| `static/icq.css` | the 90s look (off) |
| `static/features.js` | feature switches and the server address |
| `static/fonts/` | Hanken Grotesk, under the SIL Open Font License |

It uses plain HTML, CSS and JavaScript, with no framework, trackers or cookies. To look at it locally:

```sh
git clone https://github.com/karolinkas/leadership.git
cd leadership
python3 -m http.server 8000    # then open http://localhost:8000
```

You will see the interface, but it cannot answer without the server.

## Read the originals

- Simon Sinek: *Start With Why* (2009), *Leaders Eat Last* (2014), *The Infinite Game* (2019)
- Brené Brown: *Daring Greatly* (2012), *Dare to Lead* (2018)

## Contact

Interested in trying it, or in telling me what would help you? [Write to me](https://inaedera.com/pages/contact).
