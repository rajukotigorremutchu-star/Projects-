# Access management

Access to production systems is granted through groups in the identity provider. Individual grants are not allowed.

## Requesting access

Request access by opening a ticket in the access portal and naming the group you need. Your manager approves the request, and for groups that can read customer data the security team must approve it as well. Approved requests are applied within one working day.

## Break-glass accounts

Break-glass accounts exist for the case where the identity provider is down. Their credentials are sealed in the hardware vault and using one pages the security team immediately. After use, the password is rotated and a short report is filed within 24 hours.

## Access reviews

Every quarter, managers review the group memberships of their reports. Memberships that are not confirmed within 14 days are removed automatically. Service accounts are reviewed by their owning team on the same schedule.

## Leaving the company

When someone leaves, the identity provider disables their account at the end of their last working day. Personal API tokens stop working at the same moment, but tokens created for shared service accounts must be rotated by the team that owns them.
