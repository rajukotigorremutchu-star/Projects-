# On-call handbook

Each product team runs a weekly on-call rotation. The rotation changes every Tuesday at 10:00 local time so that handovers never happen on a weekend.

## Paging and response

Pages go to the primary on-call engineer first. If the page is not acknowledged within 5 minutes it escalates to the secondary, and after 15 minutes to the engineering manager. A sev-1 incident must have an incident commander named within 10 minutes of the first page.

Severity levels are defined as follows:

- Sev-1: customers cannot place or pay for orders, or data loss is suspected.
- Sev-2: a major feature is degraded for many customers but a workaround exists.
- Sev-3: a minor issue with limited customer impact.

## Handover

At handover the outgoing engineer writes a short summary of open incidents, silenced alerts and anything that is likely to page in the coming week. The incoming engineer confirms they can log in to the paging tool and the ops bastion before the outgoing engineer signs off.

## Compensation

Engineers on the primary rotation receive a fixed weekly allowance. Time spent responding to pages outside working hours is paid at 1.5 times the normal rate and can be taken as time off instead within three months.

## Postmortems

Every sev-1 and sev-2 incident gets a blameless postmortem. The draft is due within five working days and must list the timeline, the root cause, and action items with owners and due dates.
