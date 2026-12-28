// What the user reads from this module, in one place.

export const NOT_SENT = "Message not sent";
export const CHANGED =
  "The message, agent or permissions changed while Boxa was being checked. Review and send again.";
export const MODE_CHANGED =
  "Permissions changed before the message left. Check the mode on screen and send again.";
export const LEFT =
  "You left the thread while Boxa was being checked. The message is still in its draft.";
export const NO_PROJECT = "This thread does not belong to the selected Project.";
export const STARTING = "Starting this Project's Boxa…";
export const ASLEEP = "This Project's Boxa is asleep. It starts when you send a message.";

export const OFFLINE =
  "Boxa's picker is not available. Open the Lab from its shortcut and send again.";
export const NO_ANSWER = "Boxa did not answer in time. Check it in Projects, then send again.";
export const NOT_REGISTERED = "This Project is no longer registered in Boxa. Check it in Projects.";

export const HIGHER_RUNNING =
  "The running turn has higher permissions than the mode on screen, so the message was not sent into it. Queue it for the next turn, or stop this one first.";
export const SERVER_KEEPS_MODE =
  "The running turn keeps its higher permissions until it ends. Stop it first, or wait and send again.";
export const KEPT_WITH_QUEUE =
  "The permissions stay as they were, because a queued message would still start with them. Stop the turn or remove the queued message, then change them.";
export const HIGHER_ON_HOST = "An agent on HOST may run at most in Auto. The message was not sent.";
export const HIGHER_WITH_HOST_QUEUE =
  "A queued message for HOST would start with these permissions. Send it or remove it first.";
