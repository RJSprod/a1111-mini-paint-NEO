"""The settings a queued job runs at, read without a browser.

WHY THIS IS SERVER-SIDE, WHEN THE OBVIOUS SEAM IS NOT.

"Add to Queue" means *this, with this prompt and these pictures* - the
resolution, steps, guidance, LoRAs, preset and profile the user set up in
their own WanGP tab, not factory defaults. So the base of a job is the
settings that exist for the model, and the tempting way to get them is to
ask the live Gradio session for the page the user is looking at.

That cannot be the mechanism, for a reason that is not about likelihood:

*   A queued job may be admitted with the WanGP child STOPPED. Cold start is
    a server-side stage that happens *after* admission, so at the moment a
    job is composed there may be no process, no Gradio app and no session at
    all. On a fresh Forge, a fresh page, or a phone that has only ever
    opened Clipboard, there is nothing to ask.

*   A server-side caller that asks anyway gets a different session, and a
    fresh session's dict has no stored settings for the model. The getter
    then returns None, and the variant that produces the canonical shape
    assigns a key on that None and raises.

*   Reading mutates. That path takes the session's stored settings *by
    reference*, sets a key on them, and hands them to a normaliser that pops
    keys and rewrites the LoRA list. Composing would change what the user's
    own tab generates next, which is a side effect nobody asked for and
    nobody would attribute to pressing Add to Queue.

Wan2GP already keeps exactly what is wanted, process-wide: ``save_inputs``
records a snapshot of the committed form per model beside the session copy,
shared across sessions for the same reason the generation record is. It is
not factory defaults - it is what the user last committed for that model -
and reading it needs no session, mutates nothing, and works when no page has
ever been open.

So the order is: the process-wide recorded form, then the live session when
one happens to exist and was asked for, then the settings Wan2GP itself
loads for the model. The third is a real fallback and is never silent: the
job records that its base came from there and the queue says so, because a
job that quietly ran at settings nobody chose is the failure this whole file
exists to prevent.

That third one is closer to the user's own settings than its name suggests
- ``get_default_settings`` reads the model's saved settings file, which is
what Wan2GP loads into the page when you switch to that model - but it is
still not what is *on screen*, and a weight dragged since is not in it. The
page closes that gap from the other side, ahead of any press, by committing
its live form whenever inheritance is on; see the browser bridge's
``flushProactively``. This end of it does not depend on that having
happened, which is why it still works from a phone that has never opened
the WanGP tab.
"""

from __future__ import annotations

import copy
import typing

try:
    from . import compatibility, protocol
except ImportError:  # pragma: no cover - depends on how WanGP imports plugins
    import compatibility  # type: ignore[no-redef]
    import protocol  # type: ignore[no-redef]


#: A file that holds no settings WanGP can read (bridge 1.23.0): Forge's own code for
#: an output without settings, said in its words there.
NO_SETTINGS = "OUTPUT_NO_SETTINGS"

#: WanGP's attachment settings, for a build that does not hand ``ATTACHMENT_KEYS``
#: over: the pictures, videos and sounds a job is given, which a file's settings name
#: by where they were on the machine that made it.
ATTACHMENT_KEYS = ("image_start", "image_end", "image_refs", "image_guide", "image_mask",
                   "video_guide", "video_guide2", "video_guide3", "video_mask", "video_source",
                   "audio_guide", "audio_guide2", "audio_guide3", "audio_source",
                   "replace_voice_sample", "replace_voice_sample2", "custom_guide")


class ComposeError(Exception):
    """A refusal with a control-plane code."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = str(detail or "")
        super().__init__(f"{code}: {self.detail}" if self.detail else code)


class Composer:
    """One per child. Reads; never writes anything a user can see."""

    def __init__(
        self,
        compat: "compatibility.Compatibility",
        note: typing.Optional[typing.Callable[[str], None]] = None,
    ) -> None:
        self.compat = compat
        self._note = note or (lambda _text: None)
        #: The models whose table of resolutions could not be read, with why:
        #: said to WanGP's console once each (``_resolutions``).
        self._unread: typing.Set[typing.Tuple[str, str]] = set()

    def available(self) -> bool:
        """Whether a base can be composed at all on this build."""
        if self.compat.service() is not None:
            return True
        return callable(self.compat.host.read_global("get_default_settings")) or callable(
            self.compat.host.read_global("get_factory_settings")
        )

    def compose(self, model_type: str = "", session_hash: str = "", inherit: bool = True) -> dict:
        """The base for one model, and where it came from.

        ``model_type`` empty means the model this child is on, which is the
        honest answer for a job that named no model. A model this WanGP does
        not have is a refusal rather than a substitution: running a job
        against a different model than the one it was composed for is a
        different generation, and nobody pressed a button for that one.
        """
        service = self.compat.service()
        chosen = str(model_type or "").strip() or self.compat.current_model_type(service)
        if not chosen:
            raise ComposeError(protocol.COMPOSE_UNAVAILABLE, "this WanGP is on no model and the job named none")
        self._require_model(chosen)

        settings, source = self._base(service, chosen, session_hash, inherit)
        if not settings:
            raise ComposeError(protocol.COMPOSE_UNAVAILABLE, f"no settings could be read for {chosen[:60]}")

        # The base is the user's configuration and is carried through
        # untouched except for two things that are never theirs to carry: the
        # composing page's correlation id, which the executor replaces with
        # the job's own, and the model, which the job named.
        settings = copy.deepcopy(settings)
        settings["model_type"] = chosen
        settings.pop(self.compat.settings_key(compatibility.CLIENT_ID) or "client_id", None)
        # A Gradio state object would be a session handle crossing a process
        # boundary. Nothing composed here may carry one.
        settings.pop("state", None)

        if source == protocol.BASE_FACTORY and inherit:
            self._note(
                f"compose {chosen[:40]}: nothing committed for this model yet; composed from the settings "
                "WanGP itself loads for it. The job records it and the queue says so."
            )
        return {
            "ok": True,
            "settings": settings,
            "source": source,
            "model_type": chosen,
            "wan2gp_version": self.compat.wan2gp_version,
            "residency_key": self.compat.residency_key(settings, chosen),
            "model": self._model_block(chosen),
            "resolutions": self._resolutions(chosen),
        }

    def compose_file(self, path: typing.Any) -> dict:
        """Bridge 1.23.0: the settings a file WanGP made carries, as a job's base.

        For ModelSwitchRefiner's ``@object.info`` (``macros.snapshot_of_file`` on
        Forge's side): a video or picture of the user's, its own settings made a macro
        for one conversation - "My goal is not to recreate the exact image or video,
        but to get something like it". The file comes by a reference handoff the
        caller resolved (``handoff.resolve_reference``), never a path from a page.

        Read by WanGP's own reader of a file's settings, ``get_settings_from_file`` -
        the first step of its Load Settings box - twice. First with nothing of this
        WanGP's merged in and no model of its own in the state, which says which
        model made the file: one this WanGP does not have reads as none, where the
        reader would otherwise put the page's model in its place. Then over that
        model's saved defaults (``get_default_settings``, the settings WanGP loads
        when the model is chosen), as the box loads a file into a page, so the base
        holds every setting a job needs. The file's source pictures are left out
        (``ATTACHMENT_KEYS``): a macro's job is given its own. Its LoRAs that the
        model's folder does not hold are named (``missing_loras``, WanGP's own
        ``check_loras_exist`` with nothing downloaded) so the caller can refuse in a
        sentence; a LoRA WanGP knows where to fetch is not one of them, since WanGP
        downloads it when the job runs. Nothing of the user's is written: not a page,
        not a saved setting (WanGP's own ``get_default_settings`` writes a model's
        defaults file the first time they are asked for, as it does when the model is
        first chosen).
        """
        reader = self.compat.host.read_global("get_settings_from_file")
        if not callable(reader):
            raise ComposeError(protocol.COMPOSE_UNAVAILABLE, "this WanGP handed over no get_settings_from_file")
        target = str(path)
        try:
            first = reader({"model_type": None, "active_form": "add"}, target, False, False, False,
                           skip_validate_settings=True)
        except Exception as error:
            # The reader resolves a file's LoRAs against the folder of the model it
            # settled on (``get_lora_dir``), and a model this WanGP does not have
            # settles on none here, which that refuses as "loras unknown".
            if str(error) == "loras unknown":
                raise ComposeError(protocol.MODEL_UNAVAILABLE, "that file was made with a model this WanGP does not have")
            raise ComposeError(protocol.COMPOSE_UNAVAILABLE, f"WanGP's reader failed: {type(error).__name__}")
        found = first[0] if isinstance(first, (list, tuple)) and first else None
        # A record of Deepy's display (``is_deepy_display_metadata``) is handed back
        # as it is, and holds no generation's settings.
        if not isinstance(found, dict) or str(found.get("model_type") or "").strip() == "Deepy":
            raise ComposeError(NO_SETTINGS, "WanGP found no settings it can read in that file")
        chosen = str(found.get("model_type") or "").strip()
        if not chosen:
            raise ComposeError(protocol.MODEL_UNAVAILABLE, "that file was made with a model this WanGP does not have")
        self._require_model(chosen)
        try:
            read = reader({"model_type": chosen, "active_form": "add"}, target, False, True, False,
                          skip_validate_settings=True)
        except Exception as error:
            raise ComposeError(protocol.COMPOSE_UNAVAILABLE, f"WanGP's reader failed: {type(error).__name__}")
        settings = read[0] if isinstance(read, (list, tuple)) and read else None
        if not isinstance(settings, dict) or not settings:
            raise ComposeError(NO_SETTINGS, "WanGP found no settings it can read in that file")
        # The reader hands back a dict of its own each time (the file read again, over a
        # fresh read of the model's defaults file), so it is changed here as it is.
        settings["model_type"] = chosen
        settings.pop(self.compat.settings_key(compatibility.CLIENT_ID) or "client_id", None)
        settings.pop("state", None)
        attachments = self.compat.host.read_global("ATTACHMENT_KEYS")
        for key in attachments if isinstance(attachments, (list, tuple)) else ATTACHMENT_KEYS:
            settings.pop(key, None)
        missing = self._missing_loras(chosen, settings.get("activated_loras"))
        self._note(f"compose from a file: {chosen[:40]} ({len(settings)} settings"
                   + (f", {len(missing)} LoRA(s) not here" if missing else "") + ")")
        return {
            "ok": True,
            "settings": settings,
            "source": protocol.BASE_FILE,
            "model_type": chosen,
            "wan2gp_version": self.compat.wan2gp_version,
            "residency_key": self.compat.residency_key(settings, chosen),
            "model": self._model_block(chosen),
            "missing_loras": missing,
            "resolutions": self._resolutions(chosen),
        }

    def _missing_loras(self, model_type: str, loras: typing.Any) -> typing.List[str]:
        """The LoRAs of ``loras`` this model's folder does not hold, by WanGP's own
        check with nothing downloaded; none when the check cannot be made."""
        check = self.compat.host.read_global("check_loras_exist")
        if not callable(check) or not isinstance(loras, (list, tuple)):
            return []
        missing = []
        for lora in loras:
            if not isinstance(lora, str) or not lora:
                continue
            try:
                if check(model_type, [lora]):
                    missing.append(lora[:protocol.MAX_MISSING_LORA_NAME])
            except Exception:
                # A check that cannot be made is no reason to doubt the LoRA.
                continue
        return missing[:protocol.MAX_MISSING_LORAS]

    # -- the model's table of resolutions (bridge 1.24.0) --------------------

    def _resolutions(self, model_type: str) -> typing.Optional[dict]:
        """Bridge 1.24.0: the sizes WanGP's Resolution list offers for a model, and
        which of them WanGP recommends - ``protocol.normalize_resolutions``'s table.

        For SD-Neo-ModelSwitchRefiner's Conversation+ macros: a video's size "has to
        be one of wan2gp allowable resolution", and that extension's model chooses
        one from the rows WanGP recommends. Read as WanGP's own page reads it:
        ``get_resolution_choices``, the presets its dropdown offers for the model -
        WanGP's own list cut to the model's pixel budget and its largest sides and
        aligned to its block, or the model's own list alone where it locks them, the
        4K presets among them where the user's WanGP turns those on - asked with no
        current choice, so nothing "(Current)" is added; then, from WanGP's
        ``resolution_utils``, the rules that list was cut by (``resolution_metadata``)
        and whether WanGP recommends each size in its default mode
        (``assess_resolution``; for a WanGP without it, a size from the model's least
        to its budget is). Each is handed a copy of the model's definition, so
        nothing of WanGP's is written by asking.

        None from a WanGP that hands over none of this, or cannot answer: a compose
        never fails for it. WanGP's console says so once a model and reason, naming
        what was missing or the type of what went wrong - never a path.
        """
        try:
            definitions = self.compat.host.read_global("get_model_def")
            offered = self.compat.host.read_global("get_resolution_choices")
            rules = self.compat.host.read_global("resolution_utils")
            metadata_of = getattr(rules, "resolution_metadata", None)
            for name, found in (("get_model_def", definitions), ("get_resolution_choices", offered),
                                ("resolution_utils.resolution_metadata", metadata_of)):
                if not callable(found):
                    return self._unreadable(model_type, f"WanGP hands over no {name}")
            definition = definitions(model_type)
            metadata = metadata_of(dict(definition))
            choices, _current = offered("", dict(definition))
            assess = getattr(rules, "assess_resolution", None)
            least = metadata.get("resolution_min") or 0
            budget = metadata.get("resolution_budget")
            presets = []
            for label, value in choices:
                if callable(assess):
                    recommended = assess(dict(definition), value).get("status") == "recommended"
                else:
                    size = protocol.resolution_size(value)
                    recommended = size is not None and isinstance(budget, int) and least <= size[0] * size[1] <= budget
                presets.append({"value": value, "label": label, "recommended": recommended})
            table = {
                "block": metadata.get("vae_block_size"),
                "locked": bool(metadata.get("lock_resolutions")),
                "max_width": metadata.get("max_width"),
                "max_height": metadata.get("max_height"),
                "min_pixels": least,
                "budget": budget,
                "presets": presets,
            }
        except Exception as error:  # noqa: BLE001 - a table WanGP cannot give is none, never a failed compose
            return self._unreadable(model_type, type(error).__name__)
        found = protocol.normalize_resolutions(table)
        if found is None:
            return self._unreadable(model_type, "WanGP offered no size that reads")
        return found

    def _unreadable(self, model_type: str, why: str) -> None:
        """No table for this model: said to WanGP's console once a model and reason."""
        if (model_type, why) not in self._unread:
            self._unread.add((model_type, why))
            self._note(f"resolutions: {model_type[:40]}: WanGP's table could not be read ({why})")
        return None

    # -- the three sources ---------------------------------------------------

    def _base(
        self,
        service: typing.Any,
        model_type: str,
        session_hash: str,
        inherit: bool = True,
    ) -> typing.Tuple[typing.Optional[dict], str]:
        """The settings to start from, and where they came from.

        ``inherit`` False is not a fallback and not a failure: it is somebody
        saying they want WanGP to fill the job in from that model's own saved
        defaults rather than from whatever the page is set to. So the
        recorded form is not read at all - not preferred-then-skipped, not
        read-and-discarded - and the job records ``factory_defaults`` because
        that is honestly where its settings came from.
        """
        if inherit:
            recorded = self.compat.recorded_form(service, model_type)
            if recorded:
                return recorded, protocol.BASE_RECORDED
            live = self._session_form(model_type, session_hash) if session_hash else None
            if live:
                return live, protocol.BASE_SESSION
        factory = self.compat.factory_settings(model_type)
        if factory:
            return factory, protocol.BASE_FACTORY
        return None, ""

    def _session_form(self, model_type: str, session_hash: str) -> typing.Optional[dict]:
        """One named page's own settings, as an optimisation and never a rule.

        Only reached when a caller supplied a session and the process-wide
        record had nothing, and deep-copied the moment it is read because the
        seam behind it hands back the session's own dict by reference. This
        path is the one that raises on a session with no stored settings, so
        every failure here is an absence rather than an error.
        """
        getter = self.compat.host.read_global("get_model_settings")
        state = self._state_for(session_hash)
        if not callable(getter) or state is None:
            return None
        try:
            found = getter(state, model_type)
        except Exception:
            return None
        return copy.deepcopy(found) if isinstance(found, dict) and found else None

    def _state_for(self, session_hash: str) -> typing.Any:
        """The Gradio state of a named page, when this build publishes one.

        Absent on every build seen so far, which is why the session path is
        an optimisation. It is written as a lookup rather than a live event
        because a compose runs on a control-plane thread with no request.
        """
        registry = self.compat.host.read_global("session_states")
        if isinstance(registry, dict):
            found = registry.get(session_hash)
            return found if isinstance(found, dict) else None
        return None

    # -- validation ----------------------------------------------------------

    def _require_model(self, model_type: str) -> None:
        getter = self.compat.host.read_global("get_model_def")
        if not callable(getter):
            return
        try:
            definition = getter(model_type)
        except Exception:
            return
        if definition is None or definition is False:
            raise ComposeError(protocol.MODEL_UNAVAILABLE, f"{model_type[:60]} is not a model this WanGP has")

    def _model_block(self, model_type: str) -> dict:
        """The four short strings a job records its target by."""
        block = {"type": model_type, "label": "", "family": "", "architecture": ""}
        getter = self.compat.host.read_global("get_model_def")
        if callable(getter):
            try:
                definition = getter(model_type)
            except Exception:
                definition = None
            if isinstance(definition, dict):
                block["label"] = str(definition.get("name") or definition.get("label") or "")[:120]
                block["family"] = str(definition.get("family") or definition.get("group") or "")[:120]
        base = self.compat.host.read_global("get_base_model_type")
        if callable(base):
            try:
                block["architecture"] = str(base(model_type) or "")[:120]
            except Exception:
                pass
        return protocol.model_block(block)


__all__ = ["ComposeError", "Composer"]
