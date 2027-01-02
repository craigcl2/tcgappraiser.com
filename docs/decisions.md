# Decisions

What was decided, when and why, newest first. The pull request has the details. Decisions about the chat agent are in [its own log](https://github.com/craigcl2/tcgappraise-agent/blob/main/docs/decisions.md).

- **2027-01-01 – Past prices can be asked about in chat**, for one card or a visitor's own collection, with line charts. Questions about price changes across all cards are left for later. (PR 16)
- **2027-01-01 – The server keeps every day's prices.** The morning copy adds days instead of replacing them, and the earlier ones are copied once. Visitors are offered history only after 30 days of prices are loaded, so the code can go live before the data. (PR 16)
- **2026-12-30 – Price history is not on the site yet.** The server holds only the newest day's prices. TCGplayer's terms allow showing history and the server has room, so it can be added later. (no code)
- **2026-12-30 – Line and pie charts as well as bars in chat.** (PR 14)
- **2026-12-27 – Two tabs, Pokémon cards and My collection, share one chat.** (PR 10)
- **2026-12-26 – Chat is the only way to ask for a price.** The "Just want a price?" panel went first, then the endpoint behind it, which nothing else used. (PRs 3 and 9)
- **2026-12-25 – Visitors are told how many questions are left only at 20 and at 10.** The running count and the model name are no longer shown. (PR 4)
- **2026-12-23 – The sample is a real collection with 15,000 of its marks removed at random.** It replaced 12,000 made-up cards. The script that made it is not in this repository. (PR 1)
- **2026-12-14 – Saved chats are deleted after 30 days**, and visitors can delete theirs sooner. They are kept to find mistakes. (commit "Save chats for 30 days to find mistakes, with a button to delete them")
- **2026-12-12 – Anyone can chat without uploading a checklist.** (commit "Open the chat to everyone: questions about any card without an upload")
- **2026-12-11 – Chat has a daily budget and limits per visitor.** Nobody can run up the bill. (commit "Limit chat spending and uploads")
- **2026-12-11 – One small server runs everything.** At tens of users, that is simpler and cheaper than separate services. (commit "Add AWS hosting: server setup, service, web server, remote database and deploy scripts")
