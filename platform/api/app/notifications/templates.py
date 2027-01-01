"""Email wording for the notification kinds that exist today. Passwords never
appear in any message; links carry single-use tokens only.

Two facts about the deployment reach every message from here rather than from
its caller: which environment really sent it, and whether a reply reaches a
person. See `Presentation` below."""

from dataclasses import dataclass
from html import escape


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


@dataclass(frozen=True)
class Presentation:
    """How Veye presents itself in email: the environment the message really
    came from, and whether a reply reaches anybody.

    Fixed for the life of the process and set once at start-up from settings,
    because it is deployment configuration rather than per-message content —
    no caller should have to pass it, and none does."""

    environment: str = "local"
    reply_to: str | None = None


PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})
_presentation = Presentation()


def configure(*, environment: str, reply_to: str | None = None) -> None:
    """Called once by `build_runtime`. Tests that need other wording set it
    directly and restore it afterwards."""
    global _presentation
    _presentation = Presentation(environment=environment or "local", reply_to=(reply_to or None))


def presentation() -> Presentation:
    return _presentation


def _footer() -> str:
    """A real recipient must never be told their message came from a
    development environment, and a developer must always be told that it did."""
    brand = "Veye &mdash; Nutrition Reimagined."
    if _presentation.environment.lower() in PRODUCTION_ENVIRONMENTS:
        return brand
    return f"{brand} Sent from the Veye {escape(_presentation.environment)} environment &mdash; not a live message."


def _how_to_reach_us(support_email: str | None = None) -> str:
    """Where to write, truthfully.

    With a monitored Reply-To, replying works and is the simplest thing to
    offer. Without one the sender is a no-reply address, so inviting a reply
    would be a lie — the support address is offered instead. The fallback never
    points at the application, because some of these messages go to people who
    cannot sign in."""
    if _presentation.reply_to:
        return "Replying to this message reaches the Veye team."
    if support_email:
        return f"Write to {support_email} and the Veye team will pick it up."
    return "Write to the Veye team at the support address on the website."


def _wrap(title: str, paragraphs: list[str], button: tuple[str, str] | None = None) -> str:
    body = "".join(
        f'<p style="margin:0 0 14px;font-size:16px;line-height:1.5;color:#2E4A1A">{p}</p>' for p in paragraphs
    )
    cta = ""
    if button:
        label, url = button
        cta = (
            f'<p style="margin:22px 0"><a href="{escape(url, quote=True)}" '
            f'style="background:#446514;color:#fff;text-decoration:none;padding:12px 22px;border-radius:999px;'
            f'font-weight:600;display:inline-block">{escape(label)}</a></p>'
        )
    return (
        '<div style="font-family:Kumbh Sans,Arial,sans-serif;background:#FBF8F1;padding:32px">'
        '<div style="max-width:520px;margin:0 auto;background:#fff;border-radius:16px;padding:32px">'
        f'<h1 style="margin:0 0 18px;font-size:24px;color:#2E4A1A">{escape(title)}</h1>{body}{cta}'
        f'<p style="margin:26px 0 0;font-size:13px;color:#7A8A6A">{_footer()}</p>'
        "</div></div>"
    )


def welcome(first_name: str, web_base_url: str) -> Rendered:
    name = escape(first_name)
    return Rendered(
        subject="Welcome to Veye",
        text=(
            f"Hi {first_name},\n\nWelcome to the Veye program. Your account is ready.\n\n"
            f"Open your dashboard: {web_base_url}/app\n\n"
            "If you have not verified your email yet, use the separate verification message we sent you.\n"
        ),
        html=_wrap(
            "Welcome to Veye",
            [f"Hi {name},", "Welcome to the Veye program. Your account is ready.",
             "If you have not verified your email yet, use the separate verification message we sent you."],
            ("Open your dashboard", f"{web_base_url}/app"),
        ),
    )


def email_verification(first_name: str, link: str, hours: int) -> Rendered:
    name = escape(first_name)
    return Rendered(
        subject="Verify your Veye email address",
        text=(
            f"Hi {first_name},\n\nPlease confirm this email address for your Veye account:\n{link}\n\n"
            f"The link works once and expires in {hours} hours. If you did not create a Veye account, ignore this message.\n"
        ),
        html=_wrap(
            "Verify your email address",
            [f"Hi {name},", "Please confirm this email address for your Veye account.",
             f"The link works once and expires in {hours} hours. If you did not create a Veye account, ignore this message."],
            ("Verify my email", link),
        ),
    )


def password_reset(first_name: str, link: str, minutes: int) -> Rendered:
    name = escape(first_name)
    return Rendered(
        subject="Reset your Veye password",
        text=(
            f"Hi {first_name},\n\nSomeone asked to reset the password for this Veye account. "
            f"Use this link to choose a new password:\n{link}\n\n"
            f"The link works once and expires in {minutes} minutes. If this was not you, ignore this message "
            "and your password stays unchanged.\n"
        ),
        html=_wrap(
            "Reset your password",
            [f"Hi {name},",
             "Someone asked to reset the password for this Veye account. Use the button below to choose a new password.",
             f"The link works once and expires in {minutes} minutes. If this was not you, ignore this message and your password stays unchanged."],
            ("Choose a new password", link),
        ),
    )


def admin_invitation(first_name: str, link: str, hours: int, invited_by: str) -> Rendered:
    """An invitation to the admin console. Administrator access is provisioned,
    never self-served, so this link is the only way in."""
    name = escape(first_name)
    inviter = escape(invited_by)
    return Rendered(
        subject="You have been invited to the Veye admin console",
        text=(
            f"Hi {first_name},\n\n{invited_by} has invited you to the Veye admin console. "
            f"Use this link to set your password and activate the account:\n{link}\n\n"
            f"The link works once and expires in {hours} hours. If you were not expecting this invitation, "
            "ignore this message and no account is activated.\n"
        ),
        html=_wrap(
            "You have been invited to the Veye admin console",
            [f"Hi {name},",
             f"{inviter} has invited you to the Veye admin console. Use the button below to set your password "
             "and activate the account.",
             f"The link works once and expires in {hours} hours. If you were not expecting this invitation, "
             "ignore this message and no account is activated."],
            ("Set my password", link),
        ),
    )


def member_invitation(first_name: str, link: str, hours: int, invited_by: str) -> Rendered:
    """An invitation to become a Veye member. It creates nothing by itself and
    says nothing about health sharing, because accepting it decides nothing
    about that."""
    hello = f"Hi {first_name}," if first_name else "Hello,"
    inviter = escape(invited_by)
    days = max(1, hours // 24)
    return Rendered(
        subject="You are invited to Veye",
        text=(
            f"{hello}\n\n{invited_by} has invited you to Veye. Use this link to choose a password and open your "
            f"own dashboard:\n{link}\n\n"
            "You can take the Health Number quiz then, or any time later. Nothing about your health is shared with "
            f"anyone unless you choose to share it.\n\nThe link works once and expires in {days} days. If you were "
            "not expecting this, ignore this message and nothing is created.\n"
        ),
        html=_wrap(
            "You are invited to Veye",
            [escape(hello),
             f"{inviter} has invited you to Veye. Use the button below to choose a password and open your own dashboard.",
             "You can take the Health Number quiz then, or any time later. Nothing about your health is shared with "
             "anyone unless you choose to share it.",
             f"The link works once and expires in {days} days. If you were not expecting this, ignore this message "
             "and nothing is created."],
            ("Open my invitation", link),
        ),
    )


def email_change(first_name: str, link: str, hours: int, new_email: str) -> Rendered:
    """Sent to the NEW address: the change only takes effect when the person
    holding that mailbox uses the link."""
    name = escape(first_name)
    address = escape(new_email)
    return Rendered(
        subject="Confirm your new Veye email address",
        text=(
            f"Hi {first_name},\n\nSomeone asked to move a Veye account to this address ({new_email}). "
            f"Use this link to confirm it:\n{link}\n\n"
            f"The link works once and expires in {hours} hours. Until then the account keeps its current address. "
            "If this was not you, ignore this message.\n"
        ),
        html=_wrap(
            "Confirm your new email address",
            [f"Hi {name},",
             f"Someone asked to move a Veye account to this address ({address}). Use the button below to confirm it.",
             f"The link works once and expires in {hours} hours. Until then the account keeps its current address. "
             "If this was not you, ignore this message."],
            ("Confirm this address", link),
        ),
    )


def account_deactivated(first_name: str, support_email: str | None = None) -> Rendered:
    """Sent when an administrator switches an account off, so the person is
    never left guessing why they cannot sign in.

    They cannot use Contact Us inside the application any more, so the way
    back has to be an address rather than a screen."""
    name = escape(first_name)
    contact = _how_to_reach_us(support_email)
    return Rendered(
        subject="Your Veye account has been deactivated",
        text=(
            f"Hi {first_name},\n\nYour Veye account has been deactivated, so you will not be able to sign in. "
            f"Your saved results are kept.\n\nIf you think this was a mistake, let us know. {contact}\n"
        ),
        html=_wrap(
            "Your account has been deactivated",
            [f"Hi {name},",
             "Your Veye account has been deactivated, so you will not be able to sign in. Your saved results are kept.",
             f"If you think this was a mistake, let us know. {escape(contact)}"],
        ),
    )


def password_changed_notice(first_name: str, support_email: str | None = None) -> Rendered:
    """Sent once a password has actually changed, from Settings or a reset link
    (UAT row 21, 24 Dec 2026: Settings promised it and nothing was sent). It
    carries no password, link or token, so it is worth nothing to a thief; it
    is how the owner of the mailbox learns of a change they did not make."""
    name = escape(first_name)
    contact = _how_to_reach_us(support_email)
    return Rendered(
        subject="Your Veye password was changed",
        text=(
            f"Hi {first_name},\n\nThe password for your Veye account was just changed, and other devices "
            "that were signed in have been signed out.\n\n"
            f"If you made this change, there is nothing to do. If you did not, reset your password from the "
            f"sign-in page now and let us know. {contact}\n"
        ),
        html=_wrap(
            "Your password was changed",
            [f"Hi {name},",
             "The password for your Veye account was just changed, and other devices that were signed in "
             "have been signed out.",
             f"If you made this change, there is nothing to do. If you did not, reset your password from the "
             f"sign-in page now and let us know. {escape(contact)}"],
        ),
    )


def account_exists(first_name: str, web_base_url: str, support_email: str | None = None) -> Rendered:
    """Sent to an account's own address when somebody signs up with it.

    Sign-up answers the same whether or not the address has an account, so
    the screen cannot tell a stranger which addresses are members; the person
    who holds the mailbox is told here instead. It carries no link that
    grants anything: the sign-in page, where "Forgot your password?" is."""
    name = escape(first_name or "there")
    login = f"{web_base_url}/login"
    contact = _how_to_reach_us(support_email)
    return Rendered(
        subject="Someone tried to create a Veye account with your address",
        text=(
            f"Hi {first_name or 'there'},\n\nSomebody just tried to create a new Veye account with this email "
            "address. It already has a Veye account, so nothing was created and nothing about your account "
            "changed.\n\n"
            f"If it was you, sign in instead: {login}\n"
            "If you have forgotten your password, choose \"Forgot your password?\" on that page and we will "
            "email you a reset link.\n\n"
            f"If it was not you, you can ignore this message. {contact}\n"
        ),
        html=_wrap(
            "You already have a Veye account",
            [f"Hi {name},",
             "Somebody just tried to create a new Veye account with this email address. It already has a "
             "Veye account, so nothing was created and nothing about your account changed.",
             "If it was you, sign in instead. If you have forgotten your password, choose "
             "&ldquo;Forgot your password?&rdquo; on the sign-in page and we will email you a reset link.",
             f"If it was not you, you can ignore this message. {escape(contact)}"],
            ("Sign in to Veye", login),
        ),
    )


def email_changed_notice(first_name: str, previous_email: str, new_email: str, support_email: str | None = None) -> Rendered:
    """Sent to the OLD address once a change has actually taken effect.

    The confirmation link only ever goes to the new address; this is the other
    half — the person who held the old mailbox is told what happened, in
    enough detail to recognise a change they did not make. The new address is
    given in full deliberately: if somebody else moved the account, that is
    the single most useful fact the real owner can have. No password, no link
    and no token is included, so the message is worth nothing to a thief."""
    name = escape(first_name)
    contact = _how_to_reach_us(support_email)
    return Rendered(
        subject="Your Veye sign-in email address was changed",
        text=(
            f"Hi {first_name},\n\nThe email address used to sign in to your Veye account has been changed "
            f"from {previous_email} to {new_email}. Sign-in now works with the new address only, and every "
            "device that was signed in has been signed out.\n\n"
            f"If you made this change, there is nothing to do. If you did not, act now — whoever made it can "
            f"reach your account. {contact}\n"
        ),
        html=_wrap(
            "Your sign-in email address was changed",
            [f"Hi {name},",
             f"The email address used to sign in to your Veye account has been changed from "
             f"{escape(previous_email)} to {escape(new_email)}. Sign-in now works with the new address only, "
             "and every device that was signed in has been signed out.",
             f"If you made this change, there is nothing to do. If you did not, act now &mdash; whoever made it "
             f"can reach your account. {escape(contact)}"],
        ),
    )

def request_reply(subject: str, body: str, support_email: str) -> Rendered:
    """An administrator's answer to a Contact Us message, Help question or
    Join Beta request.

    The administrator's words are sent as written and nothing is added to
    them. The framing only says what the message is and where to go next, and
    it only invites a reply when a monitored Reply-To is actually configured.

    There is deliberately no "Hi <name>," line: the administrator writes the
    whole answer, their own salutation included if they want one, and a
    template greeting stacked on a typed one reads like two people talking."""
    about = f" about \u201c{subject}\u201d" if subject else ""
    about_html = f" about &ldquo;{escape(subject)}&rdquo;" if subject else ""
    where = _how_to_reach_us(support_email)
    return Rendered(
        subject=f"Veye replied to your message{(': ' + subject) if subject else ''}"[:180],
        text=f"Thank you for writing to Veye{about}. Here is our reply:\n\n{body}\n\n{where}\n",
        html=_wrap(
            "Veye replied to your message",
            [f"Thank you for writing to Veye{about_html}. Here is our reply:",
             escape(body).replace("\n", "<br />"),
             escape(where)],
        ),
    )

def companion_escalation(first_name: str, category: str, admin_link: str) -> Rendered:
    """Placeholder escalation for the team. Deliberately carries no member
    identity and no message content — minimum necessary."""
    name = escape(first_name)
    return Rendered(
        subject="Veye Companion: a conversation needs a person",
        text=(
            f"Hi {first_name},\n\nSprout handed a member conversation to the team (category: {category}). "
            f"Open the admin console to review it:\n{admin_link}\n\nNo member details are included in this message.\n"
        ),
        html=_wrap(
            "A Companion conversation needs a person",
            [f"Hi {name},", f"Sprout handed a member conversation to the team (category: {escape(category)}).",
             "No member details are included in this message."],
            ("Open the admin console", admin_link),
        ),
    )


_ARRIVED = {"contact_us": "Contact Us message", "help_question": "Help question", "join_beta": "Join Beta request"}


def request_received(kind: str, source: str, received_at, link: str) -> Rendered:
    """To the team's support address when somebody writes in. It says that one
    arrived and where to read it; never who wrote or what they wrote. Those stay
    in the console, behind its sign-in: a message can carry health details, and
    a mailbox is not the place that decides who may read them."""
    what = _ARRIVED.get(kind, "request")
    who = "a signed-in member" if source == "member" else "a visitor to the website"
    when = f"{_date(received_at)} at {received_at:%H:%M} UTC" if received_at else "just now"
    return Rendered(
        subject=f"Veye: a new {what}",
        text=(
            f"A new {what} arrived from {who} on {when}.\n\n"
            f"Read it and reply in the console:\n{link}\n\n"
            "Who wrote and what they wrote are not in this email; they stay in the console.\n"
        ),
        html=_wrap(
            f"A new {what}",
            [f"It arrived from {escape(who)} on {escape(when)}.",
             "Who wrote and what they wrote are not in this email; they stay in the console."],
            ("Read it in the console", link),
        ),
    )


def system_alert(found: list[tuple[str, str, int]], link: str) -> Rendered:
    """To the team when Veye itself is not well. One email for everything that is
    new: what, where and how often; nothing of any person."""
    lines = [f"{what} ({place}{f', {times} times' if times > 1 else ''})" for what, place, times in found]
    subject = f"Veye: {found[0][0][0].lower()}{found[0][0][1:]}" + (f" and {len(found) - 1} more" if len(found) > 1 else "")
    return Rendered(
        subject=subject[:240],
        text="Veye noticed this:\n\n" + "\n".join(f"- {line}" for line in lines) + f"\n\nWhat to do about it is in the console:\n{link}\n\nYou get one email when something new goes wrong, and another a day later if it still does.\n",
        html=_wrap("Veye noticed a problem", [escape(line) for line in lines] + ["You get one email when something new goes wrong, and another a day later if it still does."],
                   ("See what to do", link)),
    )


def _date(value) -> str:
    return value.strftime("%d %B %Y").lstrip("0") if value else ""


def prospect_confirmation(link: str, expires_at, support_email: str | None = None) -> Rendered:
    """To a visitor who saved a quiz result. Never the answers, never the
    number: an address typed into a form may not be theirs, and a health
    result does not go to an inbox nobody has proven they read."""
    until = f"until {_date(expires_at)}" if expires_at else "until you delete it"
    where = _how_to_reach_us(support_email)
    return Rendered(
        subject="Confirm your email address for Veye",
        text=(
            "You asked Veye to save your assessment result under this address.\n\n"
            f"Open this link to confirm the address is yours, add the result to a Veye account, or delete it:\n{link}\n\n"
            f"The result is kept {until}. This email does not contain your answers or your Health Number.\n\n"
            f"If this was not you, you can delete it from the same link, or ignore this message. {where}\n"
        ),
        html=_wrap(
            "Confirm your email address",
            ["You asked Veye to save your assessment result under this address.",
             f"Confirm the address is yours to add the result to a Veye account later. The result is kept {escape(until)}.",
             "This email does not contain your answers or your Health Number.",
             f"If this was not you, you can delete it from the same link, or ignore this message. {escape(where)}"],
            ("Confirm and see options", link),
        ),
    )


def _wrap_markup(title: str, body_html: str, button: tuple[str, str] | None = None) -> str:
    """`_wrap` for a body that is already markup — generated by
    `app.policies.richtext.render_html` from a validated tree, with every text
    node escaped. Never pass anything else here."""
    cta = ""
    if button:
        label, url = button
        cta = (
            f'<p style="margin:22px 0"><a href="{escape(url, quote=True)}" '
            f'style="background:#446514;color:#fff;text-decoration:none;padding:12px 22px;border-radius:999px;'
            f'font-weight:600;display:inline-block">{escape(label)}</a></p>'
        )
    return (
        '<div style="font-family:Kumbh Sans,Arial,sans-serif;background:#FBF8F1;padding:32px">'
        '<div style="max-width:520px;margin:0 auto;background:#fff;border-radius:16px;padding:32px">'
        f'<h1 style="margin:0 0 18px;font-size:24px;color:#2E4A1A">{escape(title)}</h1>{body_html}{cta}'
        f'<p style="margin:26px 0 0;font-size:13px;color:#7A8A6A">{_footer()}</p>'
        "</div></div>"
    )


SHARING_LINK_NOTE = ("This button opens the Veye app. Opening it does not share anything: you decide there, "
                     "after signing in.")


def health_sharing_request(subject: str, body_html: str, body_text: str, link: str, cta_label: str) -> Rendered:
    """The request to share, as the console's published template wrote it.
    The button only identifies the request; the decision is made in the app,
    by the signed-in member, and the email says so."""
    return Rendered(
        subject=" ".join(subject.split())[:180],
        text=f"{body_text}\n{cta_label}: {link}\n\n{SHARING_LINK_NOTE}\n",
        html=_wrap_markup(
            "A request to share your health information",
            body_html + f'<p style="margin:0 0 14px;font-size:14px;line-height:1.5;color:#5A6B4A">{escape(SHARING_LINK_NOTE)}</p>',
            (cta_label, link),
        ),
    )


def erasure_receipt(first_name: str, request_id: str, scope_label: str, completed: bool,
                    support_email: str | None = None) -> Rendered:
    """Proof that a deletion happened, with no health detail in it at all."""
    name = escape(first_name or "there")
    state = "has been deleted" if completed else "is being deleted"
    where = _how_to_reach_us(support_email)
    return Rendered(
        subject="Your Veye member profile " + ("has been deleted" if completed else "deletion has started"),
        text=(
            f"Hi {first_name or 'there'},\n\nYour Veye {scope_label} {state}. Reference: {request_id}.\n\n"
            "You were signed out of the member application straight away. This message contains no health "
            f"information.\n\n{where}\n"
        ),
        html=_wrap(
            "Your Veye member profile " + ("has been deleted" if completed else "is being deleted"),
            [f"Hi {name},", f"Your Veye {escape(scope_label)} {state}. Reference: <code>{escape(request_id)}</code>.",
             "You were signed out of the member application straight away. This message contains no health information.",
             escape(where)],
        ),
    )
