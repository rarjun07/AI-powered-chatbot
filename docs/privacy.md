# Conversation data and privacy

## What this application sends to OpenAI

For a new reply, the backend sends the current message, up to 20 recent messages from the same conversation, and the application's assistant and category instructions to the configured OpenAI model through the Responses API. The prompt assembled by this application does not include the account email or bearer token. The OpenAI API credential is used separately to authenticate the provider request.

## What this application stores

The backend stores user and assistant message text in PostgreSQL as conversation history. API routes scope conversation access to the owning account. This repository does not provide an in-app account or conversation deletion feature, and it does not define an application retention period. Records remain in the configured database until an operator removes or replaces them through database operations or backup restoration.

## Provider policies

This repository cannot determine the retention, training, or other data-use policies applicable to the OpenAI account configured for a deployment. Those depend on the provider's current terms, account type, and settings. Review the applicable provider documentation and account controls. This project makes no additional provider-retention, training, or encryption-at-rest guarantees.

Do not send highly sensitive information unless you have reviewed the applicable provider and deployment policies.
