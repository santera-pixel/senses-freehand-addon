[00:00] Speaker 1: So the first thing I want to understand is when the migration actually started, because the dashboard says one thing and the ticket says another.
[00:11] Speaker 2: Right, the migration ran on the weekend of the twelfth. The ticket was opened on the tenth, but that was just the planning ticket.
[00:24] Speaker 1: Okay, and did anyone tell the support team before it went live?
[00:31] Speaker 2: We posted in the channel on Friday. Nobody acknowledged it, which is, I think, where this whole thread comes from.
[00:44] Speaker 1: And the dashboard, which timezone is it showing?
[00:49] Speaker 2: UTC. So the twelfth, 02:00 UTC, is Friday evening for the support team.
[01:03] Speaker 1: That explains the gap. Let's write that down.
[12:20] Speaker 2: The rollback took about eleven minutes, most of it waiting on the cache to drain.
[21:05] Speaker 1: Did we lose any writes during that window?
[21:10] Speaker 2: Two, both retried successfully by the client. I have the request IDs.
[27:30] Speaker 1: Good. Let's put the timeline in the postmortem and close it out.
[27:41] Speaker 2: I'll add the channel link today.