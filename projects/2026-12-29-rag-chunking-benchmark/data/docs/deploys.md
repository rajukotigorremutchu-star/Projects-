# Deployments

Services are deployed through the release pipeline. Manual deploys from a laptop are not allowed outside an incident.

## Release windows

Production deploys run Monday to Thursday between 09:00 and 16:00 local time. Fridays, weekends and public holidays are frozen unless the incident commander approves an exception. The freeze also covers the last two weeks of December.

## Canary rollout

Every deploy starts as a canary on 5% of traffic for 20 minutes. The pipeline compares the canary's error rate and p99 latency with the stable fleet. If the error rate is more than 1.5 times the baseline, or p99 latency rises by more than 200 ms, the canary is stopped and traffic returns to the stable version automatically. After a healthy canary the rollout proceeds to 25%, 50% and 100%, with ten minutes at each step.

## Rollback

To roll back, run `release rollback <service>` or press the rollback button on the release page. A rollback redeploys the previous image without a canary and normally completes in under five minutes. Database migrations are not rolled back automatically; every migration must ship with a tested down script.

## Feature flags

New behaviour that is risky should ship behind a feature flag that defaults to off. Flags older than 90 days are reported in the weekly cleanup digest, and the owning team is expected to remove them or explain why they stay.
