# Administration

*Users, settings and the audit trail*  
Track: Foundry Operations

## Opening

The controls, and the record of who did what.

## 1. Users and Roles

Seven roles, each holding only what its job needs. A collector cannot grant permissions. A permission officer cannot approve content. Create a named account for every person: the audit trail is worthless if every action is attributed to one shared login.

On screen:

- admin, data_collector, permission_officer
- reviewer, subject_matter_reviewer
- publisher, viewer

> Use the admin account to set people up, then work under your own named account.

## 2. System Settings

Runtime configuration read from the server environment. Secret values are never sent to this dashboard; a credential is reported only as configured or not. Infrastructure health is checked live on every request.

On screen:

- Database dialect, version and round trip time
- Object storage buckets and their size limits
- Environment variables shown as set or missing, never their values

> In this screenshot the project identifiers are redacted. The dashboard itself shows them to an administrator.

## 3. Audit Logs

Who did what, and when. Read this after any surprise: it is usually the fastest answer. Permission refusals are audited too, so a refusal can be proved after the fact.

On screen:

- Actor, action, entity and timestamp
- Refused operations are recorded, not just successful ones
- Imports record licence and counts for provenance
