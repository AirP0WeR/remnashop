# Cabinet support tickets

A shop can turn on tickets under **General settings → Support**. The cabinet offers them alongside the configured Telegram and web contacts. Turning the switch off hides the entry point and stops customer access. Staff with permission can still work through the existing queue. The conversations stay in PostgreSQL. The Telegram bot keeps its existing contacts.

## Access and storage

A signed-in customer opens a ticket with a subject and an initial message. The cabinet lists only that customer's tickets. An open conversation accepts plain text replies from either side. An operator can close it. A closed conversation stays readable and a new question starts a new ticket.

The dashboard queue puts unanswered tickets first. Its permissions cover the list, conversation details and replies or closure. API tokens cannot act as customers or operators. Replies and closure use the same row lock. Audit events record the action and ticket number without copying the conversation.

Account merges move the tickets to the surviving customer. Anonymizing a customer deletes their tickets and messages. The database backup contains conversation text. Operators should treat it as private customer data.
