export default function PrivacyDisclosure({ compact = false }) {
  return (
    <aside
      aria-label="Conversation data and privacy"
      className={`privacy-disclosure${compact ? ' privacy-disclosure-compact' : ''}`}
    >
      <strong>How conversation data is handled</strong>
      <p>
        To generate a reply, this app sends OpenAI your current message, up to 20 recent messages from that conversation,
        and assistant/category instructions. The app stores conversation history in its database and scopes API access
        to your account. There is no in-app account or conversation deletion feature.
      </p>
      <p>
        This app does not determine or guarantee OpenAI’s retention or data-use practices. Check the terms and settings
        for the OpenAI account configured for this service.
      </p>
    </aside>
  );
}
