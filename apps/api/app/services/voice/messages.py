"""Customer-facing handoff confirmations for a live voice call. Written by the backend, never by
the model - the same rule ``app.services.scheduling.messages`` already applies to booking text.

Only :func:`transferring` may say a transfer is happening, and ``app.services.voice.handoff`` only
ever calls it after ``VoiceProvider.transfer_call()`` has actually confirmed the transfer.
"""


def transferring() -> str:
    return "Connecting you now, please hold."


def transfer_failed() -> str:
    return (
        "I wasn't able to connect you to the team right now, but I've passed on everything you "
        "told me and they'll call you back shortly."
    )


def no_one_available() -> str:
    return (
        "There's no one available to transfer you to right now, but I've passed on everything "
        "you told me and the team will call you back shortly."
    )
