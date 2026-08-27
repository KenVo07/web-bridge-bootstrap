# Bounded inbound selector correction

The first live command was sent once, but the initial CSS selector returned two
user-turn containers after the conversation acquired a second user message.
`bounded_inbound_commands` stopped with `StateError` before dispatch; the
disposable SQLite database contained zero tasks and zero effects.

Attribute-only CDP inspection showed that ChatGPT wraps every turn in separate
ancestor containers, so a following-sibling CSS predicate cannot order the turn
sections. No message text, cookies, or storage were read during diagnosis.

The bounded correction is a conversation-scoped XPath node-set selecting the
last section whose `data-testid` has the `conversation-turn-` prefix and which
contains a user-author-role node:

```text
xpath=(.//section[starts-with(@data-testid, "conversation-turn-")][.//*[@data-message-author-role="user"]])[last()]
```

On the exact attached page containing four turns and two user turns, it matched
one container (`conversation-turn-3`), one user content node, and one stable
provider message ID. See `CDP_TURN_STRUCTURE.json` and
`CDP_INBOUND_SELECTOR_CORRECTION.json`.

The original failed attempt remains in `PRODUCT_CANARY.json`. The authorized
canary resumes from that already-sent exact command; it does not send a second
command.

The first resume then exposed a second safe failure: long user messages include
a `collapsible-user-message-toggle` whose visible label (`Show more`) is inside
the author-role container but outside the command frame. The strict parser
rejected it before dispatch, again leaving zero tasks/effects/outbox rows.

Attribute-only inspection identified exactly one
`collapsible-user-message-content` body and exactly one author identity node.
The final selector profile therefore separates identity from content:

```text
identity: [data-message-author-role="user"]
content:  [data-message-author-role="user"] [data-testid="collapsible-user-message-content"], [data-message-author-role="user"]:not(:has([data-testid="collapsible-user-message-content"]))
```

The union yields exactly one body for both long/collapsed and short messages,
while identity binding remains on the stable author node. The final live probe
recorded one begin marker, one end marker, no disclosure label, no
non-whitespace after the frame, and a stable provider message ID. See
`CDP_SCOPED_CONTENT_STRUCTURE.json` and
`CDP_INBOUND_CONTENT_CORRECTION.json`.
