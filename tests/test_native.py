"""Discord's native desktop client (Phoenix), which exposes its UI through AccessKit.

The shapes here mirror a live Phoenix 2.0 tree: the window reports the AccessKit
framework, the document has no channel URL, the message ID sits on the article
rather than the list item, and the header is a heading holding the author button
and two timestamps, none of them with automation IDs.
"""

import sys

import pytest

from tests.test_incremental import NOW, sid, spoken
from tests.test_uia import (
    _BUTTON,
    _GROUP,
    _HEADING,
    _LIST_ITEM,
    _NAME,
    Element,
    install_uia,
    make_tree,
)

_FRAMEWORK_ID = 30024
_SEPARATOR = 50038
_TEXT = 50020


def native_message(
    message_id,
    author="Alice",
    body="hi",
    *,
    channel="2",
    short="4:13 PM",
    long_form="Sunday, December 13, 2026 4:13 PM",
    separator=False,
    toolbar=False,
    runtime=None,
):
    """One Phoenix message list item. `author=None` models a grouped continuation."""
    children = []
    if author is not None:
        children.append(
            Element(
                aria_role="heading",
                control_type=_HEADING,
                name=f"{author} {short}",
                children=[
                    Element(
                        aria_role="button",
                        control_type=_BUTTON,
                        name=author,
                        children=[Element(control_type=_TEXT, name=author)],
                    ),
                    Element(control_type=_TEXT, name=short),
                    Element(control_type=_TEXT, name=long_form),
                ],
            )
        )
    children.append(
        Element(
            aria_role="paragraph",
            control_type=_GROUP,
            automation_id=f"message-content-{message_id}",
            name=body,
            children=[Element(control_type=_TEXT, name=body)] if body else [],
        )
    )
    if toolbar:
        children.append(
            Element(
                aria_role="group",
                control_type=_GROUP,
                name="Message Actions",
                children=[
                    Element(aria_role="button", control_type=_BUTTON, name="Click to react with rofl"),
                    Element(aria_role="button", control_type=_BUTTON, name="Reply"),
                ],
            )
        )
    summary = f"{author or ''} , {body} , {short}"
    article = Element(
        aria_role="article",
        control_type=_GROUP,
        automation_id=f"chat-messages-{channel}-{message_id}",
        name=summary,
        children=children,
    )
    leading = [Element(aria_role="separator", control_type=_SEPARATOR, name="December 13, 2026")] if separator else []
    return Element(
        aria_role="listitem",
        control_type=_LIST_ITEM,
        name=summary,
        runtime_id=runtime if runtime is not None else (8, message_id % 1_000_003),
        children=[*leading, article],
    )


def native_tree(items):
    root, document = make_tree("", items)
    root.properties[_FRAMEWORK_ID] = "AccessKit"
    return root, document


def start(app_module, items):
    root, document = native_tree(items)
    uia, foreground = install_uia(root)
    foreground.appModule = app_module
    sys.modules["api"].getForegroundObject.return_value = foreground
    return root, document, uia, foreground


def snapshot_of(app_module, items):
    root, _document = native_tree(items)
    _uia, foreground = install_uia(root)
    return app_module._getSnapshotViaUIA(foreground)


@pytest.fixture()
def fixed_clock(mocker):
    mocker.patch("discord.time.time", return_value=NOW)


class TestNativeDiscovery:
    def test_reads_channel_and_message_ids_from_the_article(self, app_module):
        snapshot = snapshot_of(app_module, [native_message(41), native_message(42, "Bob", "yo")])

        assert app_module._nativeClient is True
        assert snapshot.channel_id == "discord-native:/channels/2"
        assert [message.identity for message in snapshot.messages] == [
            ("message", 41, "2"),
            ("message", 42, "2"),
        ]

    def test_document_without_a_url_is_not_searched_past(self, app_module, mocker):
        """A Chromium document without a URL sends discovery through every document."""
        search = mocker.spy(app_module, "_findChannelDocument")

        assert snapshot_of(app_module, [native_message(1)]) is not None
        search.assert_not_called()

    def test_empty_channel_yields_no_snapshot(self, app_module):
        assert snapshot_of(app_module, []) is None
        assert app_module._lastDiscoveryState == "no-channel-messages"

    def test_channel_comes_from_the_newest_message_past_trailing_non_messages(self, app_module):
        trailing = Element(control_type=_SEPARATOR, runtime_id=(3, 1))

        snapshot = snapshot_of(app_module, [native_message(7, channel="9"), trailing])

        assert snapshot.channel_id == "discord-native:/channels/9"

    def test_list_without_any_message_id_yields_no_snapshot(self, app_module):
        assert snapshot_of(app_module, [Element(name="not a message", runtime_id=(3, 1))]) is None

    def test_cached_document_skips_window_discovery(self, app_module):
        _root, _document, uia, foreground = start(app_module, [native_message(1)])
        app_module._getSnapshotViaUIA(foreground)

        snapshot = app_module._getSnapshotViaUIA(foreground)

        assert uia.ElementFromHandle.call_count == 1
        assert snapshot.channel_id == "discord-native:/channels/2"

    def test_detached_cached_document_triggers_rediscovery(self, app_module):
        _root, document, uia, foreground = start(app_module, [native_message(1)])
        app_module._getSnapshotViaUIA(foreground)

        def detached(_property_id):
            raise OSError("element not available")

        document.GetCurrentPropertyValue = detached
        app_module._getSnapshotViaUIA(foreground)

        assert uia.ElementFromHandle.call_count == 2

    def test_chromium_window_is_not_treated_as_native(self, app_module):
        root, _document = make_tree("https://discord.com/channels/1/2", [native_message(1)])
        _uia, foreground = install_uia(root)

        snapshot = app_module._getSnapshotViaUIA(foreground)

        assert app_module._nativeClient is False
        assert snapshot.channel_id == "https://discord.com/channels/1/2"
        # The Chromium path reads the message ID from the list item only.
        assert snapshot.messages[0].identity[0] == "runtime"


class TestNativeComposition:
    def texts(self, app_module, items):
        return [message.text for message in snapshot_of(app_module, items).messages]

    def test_composes_author_and_body_without_timestamps(self, app_module):
        assert self.texts(app_module, [native_message(1, "Bryn", "boo!")]) == ["Bryn, boo!"]

    def test_date_separator_and_action_toolbar_are_not_spoken(self, app_module):
        item = native_message(1, "Bryn", "boo!", separator=True, toolbar=True)

        assert self.texts(app_module, [item]) == ["Bryn, boo!"]

    def test_grouped_continuation_carries_the_author(self, app_module):
        items = [native_message(1, "Alice", "one"), native_message(2, None, "two")]

        assert self.texts(app_module, items) == ["Alice, one", "Alice, two"]

    def test_body_with_inline_elements_is_read_whole(self, app_module):
        """Emoji and mentions are children of the body; its Name already joins them."""
        item = native_message(1, "Bryn", "of course 🙂")
        content = item.children[0].children[1]
        content.children[:] = [
            Element(control_type=_TEXT, name="of course "),
            Element(aria_role="button", control_type=_BUTTON, name="🙂"),
        ]

        assert self.texts(app_module, [item]) == ["Bryn, of course 🙂"]

    def test_unnamed_body_falls_back_to_discords_summary(self, app_module):
        item = native_message(1, "Bryn", "")

        assert self.texts(app_module, [item]) == ["Bryn , , 4:13 PM"]

    def test_author_is_read_once_per_article(self, app_module):
        item = native_message(1, "Bryn", "hi")
        article = item.children[0]
        second = Element(
            aria_role="heading",
            control_type=_HEADING,
            children=[Element(aria_role="button", control_type=_BUTTON, name="Someone else")],
        )
        article.children[1:1] = [second]

        assert self.texts(app_module, [item]) == ["Bryn, hi"]

    def test_heading_deeper_than_the_header_is_not_an_author(self, app_module):
        item = native_message(1, None, "")
        article = item.children[0]
        nested = Element(
            aria_role="group",
            control_type=_GROUP,
            children=[
                Element(
                    aria_role="heading",
                    control_type=_HEADING,
                    children=[Element(aria_role="button", control_type=_BUTTON, name="Embed title")],
                )
            ],
        )
        article.children.append(nested)

        (message,) = snapshot_of(app_module, [item]).messages
        assert message.author == ""


@pytest.mark.usefixtures("fixed_clock")
class TestNativePolling:
    def test_new_message_is_announced_once(self, app_module):
        root, _document, _uia, _foreground = start(app_module, [native_message(sid(30), "Alice", "old")])
        app_module._uiaRead()

        root.messages.append(native_message(sid(1), "Bob", "new", toolbar=True))
        app_module._uiaRead()
        app_module._uiaRead()

        assert spoken() == ["Bob, new"]

    def test_existing_messages_are_a_silent_baseline(self, app_module):
        start(app_module, [native_message(sid(5), "Alice", "recent"), native_message(sid(2), "Bob", "too")])

        app_module._uiaRead()

        sys.modules["ui"].message.assert_not_called()

    def test_channel_switch_is_a_silent_baseline(self, app_module):
        root, _document, _uia, _foreground = start(app_module, [native_message(sid(30), "Alice", "here")])
        app_module._uiaRead()

        root.messages[:] = [native_message(sid(3), "Carol", "elsewhere", channel="3")]
        app_module._uiaRead()

        sys.modules["ui"].message.assert_not_called()
        assert app_module._currentChannelId == "discord-native:/channels/3"

    def test_edited_message_is_not_announced_again(self, app_module):
        root, _document, _uia, _foreground = start(app_module, [native_message(sid(30), "Alice", "old")])
        app_module._uiaRead()
        root.messages.append(native_message(sid(2), "Bob", "typo"))
        app_module._uiaRead()

        edited = root.messages[-1]
        edited.properties[_NAME] = "Bob , fixed , 4:13 PM"
        edited.children[0].children[1].properties[_NAME] = "fixed"
        app_module._uiaRead()

        assert spoken() == ["Bob, typo"]

    def test_history_command_reads_the_newest_message(self, app_module):
        start(app_module, [native_message(sid(90), "Alice", "older"), native_message(sid(60), "Bob", "newest")])

        app_module._readNthLastMessage(1)

        assert spoken() == ["Bob, newest"]
