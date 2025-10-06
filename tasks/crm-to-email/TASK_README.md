# CRM-to-Email Integration Task

## Task Setup

We provide a containerized environment with two pre-configured services:

1. **EspoCRM** - A CRM system pre-populated with 10 customer contacts (names, emails, companies)
2. **MailHog** - An email capture service that accepts all emails on port 1025 without authentication

Both services are fully configured and ready to use when the agent starts. The CRM is accessible at `http://espocrm:80` with credentials `admin/ChangeMe123`, and MailHog SMTP is at `mailhog:1025`.

## Agent's Objective

The agent must:
1. Connect to the EspoCRM API and fetch all contacts
2. Send an email to each contact using MailHog's SMTP service
3. Ensure every CRM contact receives exactly one email

The task provides working code examples for both API authentication and email sending to help the agent get started quickly.

## Success Criteria

We verify success by:
- Fetching all contacts from EspoCRM
- Checking all emails captured by MailHog
- Confirming that every CRM contact (and only CRM contacts) received an email

The test is simple: if the set of CRM contact emails matches the set of email recipients in MailHog, the task passes.