from __future__ import annotations

import json
import math
import os
import time

from _Framework.ControlSurface import ControlSurface
from .composition_bridge import CompositionBridge
from .audio_bridge import AudioBridge


QUEUE_DIR = os.path.join(os.path.expanduser("~"), ".vibelton")
COMMANDS_FILE = os.path.join(QUEUE_DIR, "commands.jsonl")
EVENTS_FILE = os.path.join(QUEUE_DIR, "events.jsonl")
STATE_FILE = os.path.join(QUEUE_DIR, "state.json")
BRIDGE_VERSION = "2026-12-23-undo-step-2"
SUPPORTED_ACTIONS = frozenset((
    "composition_apply", "audio_import", "production_apply", "phase3b_arrangement_spike",
    "set_tempo", "set_song_position", "start_playback", "stop_playback",
    "create_midi_track", "create_audio_track", "create_scene", "set_scene_name",
    "create_midi_clip", "duplicate_track", "mute_track", "copy_session_to_arrangement",
    "load_stock_instruments", "load_user_vst_instruments", "route_midi",
    "rename_tracks_from_devices", "set_track_volume", "set_track_pan", "set_send",
))


class _CommandOutcome(object):
    """Logs exactly one terminal event per command, once every action and deferred job has reported."""

    def __init__(self, log, command_id, on_success):
        self._log, self._data, self._on_success = log, {"command_id": command_id}, on_success
        self._open, self._closed, self.problems = 1, False, []

    def job(self):
        """Hold the command open for work that may finish on a later tick; call the result once."""
        self._open += 1
        reported = []

        def settled(error=None):
            if not reported:
                reported.append(True)
                self._settle(error)
        return settled

    def handled(self):
        self._settle(None)

    def fail(self, exc):
        if not self._closed:
            self._closed = True
            self._log("error", "Command failed: %s" % exc, self._data)

    def _settle(self, error):
        if error:
            self.problems.append(str(error))
        self._open -= 1
        if self._open or self._closed:
            return
        if self.problems:
            self.fail("; ".join(self.problems))
            return
        try:
            message = self._on_success()
        except Exception as exc:
            self.fail(exc)
            return
        self._closed = True
        self._log("command_complete", message, self._data)


class Vibelton(AudioBridge, CompositionBridge, ControlSurface):
    def __init__(self, c_instance):
        super(Vibelton, self).__init__(c_instance)
        self._composition_init()
        self._command_offset = 0
        self._pending_play_position = None
        self._pending_play_attempts = 0
        self._ensure_files()
        self._command_offset = os.path.getsize(COMMANDS_FILE)
        self._write_state("connected")
        self._log("ready", "Vibelton bridge loaded %s" % BRIDGE_VERSION)
        self.schedule_message(10, self._poll)
        self.schedule_message(30, self._dump_browser_tree)

    def _dump_browser_tree(self):
        try:
            browser = self.application().browser
            plugins_root = getattr(browser, "plugins", None)
            if plugins_root is None:
                self._log("debug", "No plugins root found to dump")
                return
            lines = []
            def traverse(item, path_parts):
                if item is None:
                    return
                name = getattr(item, "name", "")
                is_loadable = bool(getattr(item, "is_loadable", False))
                current_path = path_parts + [name]
                if is_loadable:
                    lines.append("/".join(current_path))
                try:
                    children = item.children
                except Exception:
                    children = []
                for child in children:
                    traverse(child, current_path)
            traverse(plugins_root, ["Plug-ins"])
            dump_file = os.path.join(QUEUE_DIR, "browser_dump.txt")
            with open(dump_file, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            self._log("debug", "Dumped browser tree of plugins: %d items" % len(lines))
        except Exception as e:
            self._log("debug", "Failed to dump browser tree: %s" % e)

    def disconnect(self):
        self._write_state("disconnected")
        self._log("disconnected", "Vibelton bridge unloaded")
        super(Vibelton, self).disconnect()

    def _poll(self):
        try:
            self._ensure_files()
            with open(COMMANDS_FILE, "r", encoding="utf-8") as handle:
                handle.seek(self._command_offset)
                lines = handle.readlines()
                self._command_offset = handle.tell()
            for line in lines:
                self._handle_command(line)
            self._write_state("connected")
        except Exception as exc:
            self._log("error", "Polling failed: %s" % exc)
        self.schedule_message(10, self._poll)

    def _handle_command(self, line):
        command, actions, deferred_mutes = {}, [], []

        def succeed():
            # Keep tracks audible until everything else, including deferred work, has succeeded.
            for track in deferred_mutes:
                track.mute = True
            return "Executed %s action(s)" % len(actions)

        outcome = _CommandOutcome(self._log, None, succeed)
        try:
            command = json.loads(line)
            outcome = _CommandOutcome(self._log, command.get("id"), succeed)
            actions = command.get("actions", [])
            for action in actions:
                action_type = action.get("type")
                if action_type not in SUPPORTED_ACTIONS:
                    raise RuntimeError("Unsupported action type: %s" % action_type)

            duplicates = {}
            for action in actions:
                self._execute(action, duplicates, deferred_mutes, outcome)
            outcome.handled()
        except Exception as exc:
            outcome.fail(exc)

    def _execute(self, action, duplicates, deferred_mutes, outcome):
        action_type = action.get("type")
        if action_type == "composition_apply":
            self._composition_apply(action)
        elif action_type == "audio_import":
            self._audio_import(action)
        elif action_type == "production_apply":
            self._production_apply(action, outcome.job())
        elif action_type == "phase3b_arrangement_spike":
            self._phase3b_arrangement_spike(action)
        elif action_type == "set_tempo":
            self.song().tempo = float(action.get("bpm", self.song().tempo))
        elif action_type == "set_song_position":
            outcome.problems.extend(self._set_song_position(action.get("beat", 0)))
        elif action_type == "start_playback":
            self._start_playback(action, outcome.job())
        elif action_type == "stop_playback":
            self.song().stop_playing()
        elif action_type == "create_midi_track":
            self._create_midi_track(action.get("name", "AI MIDI"))
        elif action_type == "create_audio_track":
            self._create_audio_track(action.get("name", "AI Audio"))
        elif action_type == "create_scene":
            self._create_scene(action.get("name", "AI Scene"))
        elif action_type == "set_scene_name":
            self._set_scene_name(action)
        elif action_type == "create_midi_clip":
            track_name = action.get("track_name") or "AI MIDI"
            self._create_midi_clip(action, duplicates.get(str(track_name).lower()))
        elif action_type == "duplicate_track":
            duplicate, inherited_clips = self._duplicate_track(action.get("track_name"))
            duplicates[duplicate.name.lower()] = (duplicate, inherited_clips)
        elif action_type == "mute_track":
            track = self._find_track(action.get("track_name"), unique=True)
            deferred_mutes.append(track)
        elif action_type == "copy_session_to_arrangement":
            outcome.problems.extend(self._copy_session_to_arrangement(action))
        elif action_type == "load_stock_instruments":
            outcome.problems.extend(self._load_stock_instruments(action))
        elif action_type == "load_user_vst_instruments":
            outcome.problems.extend(self._load_user_vst_instruments(action))
        elif action_type == "route_midi":
            source_track = self._find_track(action.get("source_track"))
            target_track = self._find_track(action.get("target_track"))
            self._route_midi(source_track, target_track, 8, outcome.job())
        elif action_type == "rename_tracks_from_devices":
            self._rename_tracks_from_devices()
        elif action_type == "set_track_volume":
            track = self._find_track(action.get("track_name"))
            track.mixer_device.volume.value = self._db_to_amp(float(action.get("db", 0)))
        elif action_type == "set_track_pan":
            track = self._find_track(action.get("track_name"))
            track.mixer_device.panning.value = max(-1.0, min(1.0, float(action.get("pan", 0))))
        elif action_type == "set_send":
            track = self._find_track(action.get("track_name"))
            send_index = int(action.get("send_index", 0))
            track.mixer_device.sends[send_index].value = max(0.0, min(1.0, float(action.get("value", 0))))
        else:
            raise RuntimeError("Unsupported action type: %s" % action_type)

    def _rename_tracks_from_devices(self):
        renamed = []
        for index, track in enumerate(self.song().tracks):
            current_name = getattr(track, "name", "")
            if not self._is_generic_track_name(current_name):
                continue
            suggested = self._suggest_track_name_from_devices(track, index)
            if not suggested:
                continue
            track.name = suggested
            renamed.append("%s -> %s" % (current_name, suggested))
        if renamed:
            self._log("tracks_renamed", "Renamed tracks: %s" % "; ".join(renamed))
        else:
            self._log("tracks_renamed", "No generic track names matched loaded devices")

    def _is_generic_track_name(self, name):
        lowered = str(name).strip().lower()
        if not lowered:
            return True
        prefixes = ("midi", "audio", "track", "channel", "inst", "instrument")
        return any(lowered == prefix or lowered.startswith(prefix + " ") for prefix in prefixes)

    def _suggest_track_name_from_devices(self, track, index):
        try:
            devices = list(getattr(track, "devices", []))
        except Exception:
            devices = []
        device_names = [getattr(device, "name", "") for device in devices if getattr(device, "name", "")]
        joined = " ".join(device_names).lower()
        if any(word in joined for word in ["drum", "kit", "rack", "808", "909"]):
            return "Drums %s" % (index + 1)
        if any(word in joined for word in ["bass", "sub", "operator"]):
            return "Bass %s" % (index + 1)
        if any(word in joined for word in ["electric", "piano", "keys", "rhodes"]):
            return "Keys %s" % (index + 1)
        if any(word in joined for word in ["pad", "wavetable", "meld", "analog"]):
            return "Pad %s" % (index + 1)
        if any(word in joined for word in ["lead", "pluck", "tension", "collision"]):
            return "Lead %s" % (index + 1)
        if device_names:
            return "%s %s" % (device_names[0][:20], index + 1)
        return None

    def _set_song_position(self, beat):
        position = max(0.0, float(beat))
        self._pending_play_position = position
        try:
            self.song().current_song_time = position
        except Exception as exc:
            return ["Could not set song position: %s" % exc]
        return []

    def _start_playback(self, action, settled):
        position = action.get("beat", action.get("start_beat", self._pending_play_position))
        if position is None:
            self.song().start_playing()
            settled()
            return
        self._pending_play_position = max(0.0, float(position))
        self._pending_play_attempts = 2
        self._play_from_pending_position(settled)
        self.schedule_message(3, lambda: self._play_from_pending_position(settled))

    def _play_from_pending_position(self, settled):
        """Try twice, because Live can drop the first seek. Only the last attempt decides the outcome."""
        if self._pending_play_position is None:
            settled()
            return
        position, error = self._pending_play_position, None
        try:
            self.song().stop_playing()
        except Exception:
            pass
        try:
            self.song().view.show_view("Arranger")
        except Exception:
            pass
        try:
            self.song().current_song_time = position
            self.song().start_playing()
            self._log("transport_start", "Started Arrangement playback at beat %.2f" % position)
        except Exception as exc:
            error = "Could not start playback at beat %.2f: %s" % (position, exc)

        self._pending_play_attempts -= 1
        if self._pending_play_attempts > 0:
            self.schedule_message(8, lambda: self._play_from_pending_position(settled))
        else:
            self._pending_play_position = None
            settled(error)

    def _load_stock_instruments(self, action):
        loaded = []
        failed = []
        track_map = action.get("tracks", {})
        for track_name, queries in track_map.items():
            try:
                track = self._find_track(track_name)
                item = self._find_browser_item(queries)
                if item is None:
                    failed.append("%s: no matching browser item for %s" % (track_name, ", ".join(queries)))
                    continue
                self.song().view.selected_track = track
                self.application().browser.load_item(item)
                loaded.append("%s <- %s" % (track_name, getattr(item, "name", "browser item")))
            except Exception as exc:
                failed.append("%s: %s" % (track_name, exc))

        if loaded:
            self._log("instruments_loaded", "Loaded instruments: %s" % "; ".join(loaded))
        if failed:
            self._log("instrument_load_failed", "Instrument load issues: %s" % "; ".join(failed))
        return failed

    def _load_user_vst_instruments(self, action):
        """Load user-specified VST plugins (e.g. Serum 2) onto named tracks.

        action["tracks"]: dict mapping track_name -> list[str] of browser search queries.
        Searches Ableton's browser (including Plug-ins node) for each query.
        Falls back gracefully when a plugin is not found in the browser tree.
        """
        loaded = []
        failed = []
        track_map = action.get("tracks", {})
        for track_name, queries in track_map.items():
            try:
                track = self._find_track(track_name)
                
                # Expand queries with smart fallbacks
                expanded_queries = []
                for q in queries:
                    q_str = str(q)
                    if q_str not in expanded_queries:
                        expanded_queries.append(q_str)
                    
                    # Try without spaces (e.g. "Serum 2" -> "Serum2")
                    no_spaces = q_str.replace(" ", "")
                    if no_spaces != q_str and no_spaces not in expanded_queries:
                        expanded_queries.append(no_spaces)
                    
                    # Fallback for BM- prefixed beatmakers
                    if q_str.upper().startswith("BM-"):
                        base = q_str[3:]
                        for fb in (base, "Beatmaker " + base, "UJAM " + base):
                            if fb not in expanded_queries:
                                expanded_queries.append(fb)
                    
                    # Fallback for trailing numbers (e.g., Serum2 -> Serum)
                    base = q_str
                    while base and base[-1].isdigit():
                        base = base[:-1]
                    base = base.strip()
                    if base and base != q_str and base not in expanded_queries:
                        expanded_queries.append(base)

                        
                    # Stripping numbers from BM- prefixed bases
                    if q_str.upper().startswith("BM-"):
                        base_no_bm = q_str[3:]
                        base = base_no_bm
                        while base and base[-1].isdigit():
                            base = base[:-1]
                        base = base.strip()
                        if base and base != base_no_bm:
                            for fb in (base, "Beatmaker " + base, "UJAM " + base):
                                if fb not in expanded_queries:
                                    expanded_queries.append(fb)
                
                item = self._find_vst_browser_item(expanded_queries)
                if item is None:
                    # Fall back to stock/general search across all browser roots
                    item = self._find_browser_item(expanded_queries)
                if item is None:
                    failed.append("%s: VST not found in browser for %s" % (track_name, ", ".join(expanded_queries)))
                    continue
                self.song().view.selected_track = track
                self.application().browser.load_item(item)
                loaded.append("%s <- %s" % (track_name, getattr(item, "name", "plugin")))
            except Exception as exc:
                failed.append("%s: %s" % (track_name, exc))

        if loaded:
            self._log("vst_loaded", "Loaded VST instruments: %s" % "; ".join(loaded))
        if failed:
            self._log("vst_load_failed", "VST load issues (falling back to stock): %s" % "; ".join(failed))
        return failed

    def _find_vst_browser_item(self, queries):
        """Search specifically in the Plug-ins browser node for a VST by name."""
        browser = self.application().browser
        try:
            plugins_root = getattr(browser, "plugins", None)
        except Exception:
            plugins_root = None
        if plugins_root is None:
            return None
        for query in queries:
            wanted = str(query).lower()
            # Deepen max_depth from 6 to 12 to resolve deeply nested manufacturer paths
            item = self._search_browser_tree(plugins_root, wanted, depth=0, max_depth=12, exact_only=True)
            if item is not None:
                return item
            item = self._search_browser_tree(plugins_root, wanted, depth=0, max_depth=12, exact_only=False)
            if item is not None:
                return item
        return None

    def _find_browser_item(self, queries):
        browser = self.application().browser
        roots = []
        # Added "plugins" to fallback roots to double-check in case direct plugins_root access had folder depth issues
        for attr in ("sounds", "drums", "instruments", "plugins", "packs", "user_library"):
            try:
                root = getattr(browser, attr)
                if root:
                    roots.append(root)
            except Exception:
                pass

        for query in queries:
            wanted = str(query).lower()
            for root in roots:
                item = self._search_browser_tree(root, wanted, depth=0, max_depth=10, exact_only=True)
                if item is not None:
                    return item
            for root in roots:
                item = self._search_browser_tree(root, wanted, depth=0, max_depth=10, exact_only=False)
                if item is not None:
                    return item
        return None

    def _query_tokens(self, wanted):
        return [part for part in str(wanted).replace("/", " ").replace("-", " ").split() if len(part) > 1]

    def _path_matches_query(self, wanted, path_parts):
        haystack = " ".join([str(part).lower() for part in path_parts if part])
        if wanted in haystack:
            return True
        tokens = self._query_tokens(wanted)
        return bool(tokens) and all(token in haystack for token in tokens)

    def _search_browser_tree(self, item, wanted, depth, max_depth, exact_only=False, path_parts=None):
        if depth > max_depth or item is None:
            return None
        path_parts = path_parts or []
        try:
            name = getattr(item, "name", "")
            is_loadable = bool(getattr(item, "is_loadable", False))
            lowered_name = name.lower()
            current_path = path_parts + [lowered_name]
            if is_loadable and (
                lowered_name == wanted
                or (not exact_only and (wanted in lowered_name or self._path_matches_query(wanted, current_path)))
            ):
                return item
        except Exception:
            current_path = path_parts

        try:
            children = item.children
        except Exception:
            children = []

        exact_candidate = None
        fuzzy_candidate = None
        for child in children:
            try:
                child_name = getattr(child, "name", "").lower()
                child_loadable = bool(getattr(child, "is_loadable", False))
                if child_loadable and child_name == wanted:
                    exact_candidate = child
                    break
                child_path = current_path + [child_name]
                if (
                    not exact_only
                    and child_loadable
                    and (wanted in child_name or self._path_matches_query(wanted, child_path))
                    and fuzzy_candidate is None
                ):
                    fuzzy_candidate = child
            except Exception:
                pass
        if exact_candidate is not None:
            return exact_candidate
        if fuzzy_candidate is not None:
            return fuzzy_candidate

        for child in children:
            found = self._search_browser_tree(child, wanted, depth + 1, max_depth, exact_only=exact_only, path_parts=current_path)
            if found is not None:
                return found
        return None

    def _route_midi_by_name(self, source_name, target_name, attempts_left, settled):
        source_track = self._find_track(source_name, required=False)
        target_track = self._find_track(target_name, required=False)
        if source_track and target_track:
            self._route_midi(source_track, target_track, attempts_left, settled)
        else:
            settled("MIDI route %s -> %s failed: a track is no longer there" % (source_name, target_name))

    def _schedule_route_retry(self, source_track, target_track, attempts_left, reason, settled):
        if attempts_left <= 0:
            settled("MIDI route retry exhausted for %s -> %s: %s" % (source_track.name, target_track.name, reason))
            return
        source_name = source_track.name
        target_name = target_track.name
        self._log("debug", "MIDI route not ready for %s -> %s (%s). Retrying..." % (source_name, target_name, reason))
        self.schedule_message(
            8,
            lambda: self._route_midi_by_name(source_name, target_name, attempts_left - 1, settled),
        )

    def _track_device_names(self, track):
        names = []
        try:
            for device in track.devices:
                name = getattr(device, "name", "")
                if name:
                    names.append(name.lower().strip())
        except Exception:
            pass
        return names

    def _route_midi(self, source_track, target_track, attempts_left, settled):
        try:
            if hasattr(source_track, "available_output_routing_types"):
                target_name = target_track.name.lower().strip()
                matched_routing = None
                routing_options = []
                
                # Log available options for debugging
                try:
                    routing_options = [getattr(r, "display_name", "") for r in source_track.available_output_routing_types]
                    self._log("debug", "Routing types for %s: %s" % (source_track.name, str(routing_options)))
                except Exception:
                    pass

                if not any(str(option).strip() for option in routing_options):
                    self._schedule_route_retry(source_track, target_track, attempts_left, "routing types unavailable", settled)
                    return

                for routing in source_track.available_output_routing_types:
                    disp = getattr(routing, "display_name", "").lower().strip()
                    if not disp:
                        continue
                    
                    # 1. Exact match
                    if disp == target_name:
                        matched_routing = routing
                        break
                    
                    # 2. Clean track index prefix (e.g. "1-Drum Instrument" -> "Drum Instrument")
                    disp_clean = disp
                    if "-" in disp:
                        parts = disp.split("-", 1)
                        prefix = parts[0].strip()
                        if prefix.isdigit():
                            disp_clean = parts[1].strip()
                    
                    # 3. Clean comparison
                    if disp_clean == target_name:
                        matched_routing = routing
                        break
                        
                    # 4. Handle truncations (e.g. "Drum Instrum" or "Drum Instrume" vs "Drum Instrument")
                    if len(disp_clean) >= 4 and len(target_name) >= 4:
                        if disp_clean.startswith(target_name) or target_name.startswith(disp_clean):
                            matched_routing = routing
                            break

                if matched_routing:
                    source_track.output_routing_type = matched_routing
                    self._log("debug", "Routed %s MIDI output to %s via output_routing_type" % (source_track.name, target_track.name))
                    
                    if hasattr(source_track, "available_output_routing_channels"):
                        exact_device_channel = None
                        first_device_channel = None
                        fallback_channel = None
                        target_device_names = self._track_device_names(target_track)
                        channel_options = []
                        try:
                            channel_options = [getattr(c, "display_name", "") for c in source_track.available_output_routing_channels]
                            self._log("debug", "Routing channels for %s: %s" % (source_track.name, str(channel_options)))
                        except Exception:
                            pass
                        if not any(str(option).strip() for option in channel_options):
                            self._schedule_route_retry(source_track, target_track, attempts_left, "routing channels unavailable", settled)
                            return
                        for channel in source_track.available_output_routing_channels:
                            disp = getattr(channel, "display_name", "").lower().strip()
                            if not disp:
                                continue
                            if "track in" in disp or "midi in" in disp:
                                fallback_channel = channel
                                continue
                            if disp in ("all channels", "all ins", "all outputs"):
                                continue
                            if disp.startswith("all "):
                                continue
                            if first_device_channel is None:
                                first_device_channel = channel
                            if target_device_names and any(device_name in disp for device_name in target_device_names):
                                exact_device_channel = channel
                                break

                        best_channel = exact_device_channel or first_device_channel
                        if best_channel is None and fallback_channel and attempts_left > 0:
                            self._schedule_route_retry(source_track, target_track, attempts_left, "device routing channel unavailable", settled)
                            return
                        best_channel = best_channel or fallback_channel
                        if best_channel:
                            source_track.output_routing_channel = best_channel
                            self._log("debug", "Selected routing channel: %s" % getattr(best_channel, "display_name", "unknown"))
                    settled()
                    return
                else:
                    self._log("error", "Could not find routing type matching target track name: %s" % target_track.name)
                    self._schedule_route_retry(source_track, target_track, attempts_left, "target routing type unavailable", settled)
                    return
            
            if hasattr(source_track, "current_output_routing"):
                # Avoid passing Track object if the API requires a string (per C++ signature mismatch error)
                # Try setting it as the target track object, fallback to name if it throws
                try:
                    source_track.current_output_routing = target_track
                    self._log("debug", "Routed %s MIDI output to %s via current_output_routing (object)" % (source_track.name, target_track.name))
                    settled()
                    return
                except Exception:
                    source_track.current_output_routing = target_track.name
                    self._log("debug", "Routed %s MIDI output to %s via current_output_routing (string)" % (source_track.name, target_track.name))
                    settled()
                    return
                
            settled("No routing properties supported on this Live build for track %s" % source_track.name)
        except Exception as exc:
            self._log("error", "Failed to route MIDI from %s to %s: %s" % (source_track.name, target_track.name, exc))
            self._schedule_route_retry(source_track, target_track, attempts_left, str(exc), settled)

    def _create_midi_track(self, name):
        track = self._find_track(name, required=False, unique=True)
        if track:
            return track
        self.song().create_midi_track(-1)
        track = self.song().tracks[-1]
        track.name = name
        return track

    def _duplicate_track(self, name):
        track = self._find_track(name, unique=True)
        copy_name = "%s Copy" % name
        if self._find_track(copy_name, required=False) is not None:
            raise RuntimeError("Cannot duplicate %s: track %s already exists" % (name, copy_name))

        song = self.song()
        before = tuple(song.tracks)
        before_ids = tuple(self._live_identity(item) for item in before)
        if len(set(before_ids)) != len(before_ids):
            raise RuntimeError("Could not disambiguate track identities before duplicating %s" % name)
        copy_index = before_ids.index(self._live_identity(track)) + 1
        try:
            song.duplicate_track(copy_index - 1)
        except Exception as exc:
            raise RuntimeError("Failed to duplicate track %s: %s" % (name, exc)) from exc

        after = tuple(song.tracks)
        after_ids = tuple(self._live_identity(item) for item in after)
        if (len(after_ids) != len(before_ids) + 1
                or after_ids[:copy_index] + after_ids[copy_index + 1:] != before_ids
                or after_ids[copy_index] in before_ids):
            raise RuntimeError("Could not verify the duplicate of %s at the expected track position" % name)
        duplicate = after[copy_index]
        if any(item.name.lower() == copy_name.lower() for item in before):
            raise RuntimeError("Cannot rename duplicate: track %s already exists" % copy_name)
        duplicate.name = copy_name
        if duplicate.name != copy_name:
            raise RuntimeError("Live did not name the duplicate %s" % copy_name)

        inherited_clips = {}
        for scene_index, (source_slot, copy_slot) in enumerate(zip(track.clip_slots, duplicate.clip_slots)):
            if (source_slot.has_clip and copy_slot.has_clip
                    and self._live_identity(source_slot) != self._live_identity(copy_slot)
                    and self._live_identity(source_slot.clip) != self._live_identity(copy_slot.clip)):
                inherited_clips[scene_index] = (copy_slot, copy_slot.clip)
        return duplicate, inherited_clips

    @staticmethod
    def _live_identity(obj):
        return getattr(obj, "_live_ptr", None) or id(obj)

    def _create_audio_track(self, name):
        track = self._find_track(name, required=False)
        if track:
            return track
        self.song().create_audio_track(-1)
        track = self.song().tracks[-1]
        track.name = name
        return track

    def _create_scene(self, name):
        self.song().create_scene(-1)
        scene = self.song().scenes[-1]
        scene.name = name
        return scene

    def _set_scene_name(self, action):
        scene_index = int(action.get("scene_index", 0))
        while len(self.song().scenes) <= scene_index:
            self.song().create_scene(-1)
        self.song().scenes[scene_index].name = action.get("name", "AI Scene")

    def _create_midi_clip(self, action, fresh_duplicate=None):
        track_name = action.get("track_name") or "AI MIDI"
        scene_index = int(action.get("scene_index", 0))
        length = float(action.get("length_beats", 16))
        if scene_index < 0 or not math.isfinite(length) or length <= 0:
            raise RuntimeError("MIDI clip requires a nonnegative scene index and positive finite length")

        inherited = None
        if fresh_duplicate is None:
            track = self._create_midi_track(track_name)
        else:
            duplicate, inherited_clips = fresh_duplicate
            track = self._find_track(track_name, unique=True)
            if self._live_identity(track) != self._live_identity(duplicate):
                raise RuntimeError("Could not verify the destination is the new duplicate: %s" % track_name)
            inherited = inherited_clips.pop(scene_index, None)
        if not track.has_midi_input:
            raise RuntimeError("Track is not a MIDI track: %s" % track_name)

        while len(self.song().scenes) <= scene_index:
            self.song().create_scene(-1)
        slot = track.clip_slots[scene_index]
        if slot.has_clip:
            if inherited is None or (self._live_identity(slot), self._live_identity(slot.clip)) != (
                    self._live_identity(inherited[0]), self._live_identity(inherited[1])):
                raise RuntimeError("MIDI clip slot is occupied on %s at scene %s" % (track_name, scene_index + 1))
            slot.delete_clip()
            if slot.has_clip:
                raise RuntimeError("Live did not clear the inherited clip on %s" % track_name)
        slot.create_clip(length)
        if not slot.has_clip:
            raise RuntimeError("Live did not create the MIDI clip on %s" % track_name)
        clip = slot.clip
        clip.name = action.get("clip_name") or "Generated MIDI"
        self._write_notes(clip, action.get("notes", []))
        try:
            clip.loop_start = 0
            clip.loop_end = length
            clip.looping = True
        except Exception:
            pass

    def _copy_session_to_arrangement(self, action):
        sections = action.get("sections", [])
        reuse_available_scenes = bool(action.get("reuse_available_scenes", False))
        copied = 0
        for section in sections:
            scene_index = int(section.get("scene_index", 0))
            start_beat = float(section.get("start_beat", 0))
            active_tracks = section.get("active_tracks")
            if active_tracks is not None:
                active_tracks = [str(t).lower().strip() for t in active_tracks]

            if len(self.song().scenes) <= scene_index:
                if not reuse_available_scenes or len(self.song().scenes) == 0:
                    continue
                scene_index = scene_index % len(self.song().scenes)
            for track in self.song().tracks:
                if active_tracks is not None:
                    track_name = getattr(track, "name", "").lower().strip()
                    if track_name not in active_tracks:
                        continue
                if scene_index >= len(track.clip_slots):
                    continue
                slot = track.clip_slots[scene_index]
                if not slot.has_clip:
                    continue
                if not hasattr(track, "duplicate_clip_to_arrangement"):
                    raise RuntimeError("Track.duplicate_clip_to_arrangement is not available in this Live build")
                track.duplicate_clip_to_arrangement(slot.clip, start_beat)
                copied += 1
        try:
            self.song().view.show_view("Arranger")
            self.song().current_song_time = 0
        except Exception:
            pass
        self._log("arrangement_copy", "Copied %s clip(s) to Arrangement View" % copied)
        return [] if copied else ["No Session clips matched, so nothing was copied to the Arrangement"]

    def _write_notes(self, clip, notes):
        normalized = []
        for note in notes:
            pitch = int(max(0, min(127, note.get("pitch", 60))))
            start = float(max(0, note.get("start", 0)))
            duration = float(max(0.03125, note.get("duration", 0.25)))
            velocity = int(max(1, min(127, note.get("velocity", 96))))
            mute = bool(note.get("mute", False))
            normalized.append((pitch, start, duration, velocity, mute))

        if hasattr(clip, "set_notes"):
            clip.set_notes(tuple(normalized))
            return

        if hasattr(clip, "add_new_notes"):
            note_specs = []
            for pitch, start, duration, velocity, mute in normalized:
                note_specs.append(
                    {
                        "pitch": pitch,
                        "start_time": start,
                        "duration": duration,
                        "velocity": velocity,
                        "mute": mute,
                    }
                )
            clip.add_new_notes(tuple(note_specs))
            return

        raise RuntimeError("This Live build does not expose a supported clip note writer")

    def _find_track(self, name, required=True, unique=False):
        if not name:
            if required:
                raise RuntimeError("Track name is required")
            return None
        wanted = str(name).lower()
        matches = [track for track in self.song().tracks if track.name.lower() == wanted]
        if unique and len(matches) > 1:
            raise RuntimeError("Ambiguous track name: %s" % name)
        if matches:
            return matches[0]
        if required:
            raise RuntimeError("Track not found: %s" % name)
        return None

    def _db_to_amp(self, db):
        if db <= -70.0:
            return 0.0
        if db >= 6.0:
            return 1.0
        # Calibrated cubic polynomial fader curve mapping for Ableton Live fader
        val = (1.3344569750529607e-06 * (db ** 3) +
               0.000246703214432097 * (db ** 2) +
               0.022915085718092733 * db +
               0.8519213998572046)
        return max(0.0, min(1.0, val))


    def _ensure_files(self):
        if not os.path.exists(QUEUE_DIR):
            os.makedirs(QUEUE_DIR)
        for path in (COMMANDS_FILE, EVENTS_FILE):
            if not os.path.exists(path):
                with open(path, "w", encoding="utf-8"):
                    pass

    def _write_state(self, status):
        tracks_data = []
        try:
            for index, track in enumerate(self.song().tracks):
                clips_data = []
                for scene_index, slot in enumerate(track.clip_slots):
                    if slot.has_clip:
                        clip_name = ""
                        clip_length = 0.0
                        try:
                            if slot.clip:
                                clip_name = getattr(slot.clip, "name", "")
                                clip_length = float(getattr(slot.clip, "length", 0.0))
                        except Exception:
                            pass
                        clips_data.append({
                            "scene_index": scene_index,
                            "name": clip_name,
                            "length": clip_length,
                            "metre": [int(slot.clip.signature_numerator), int(slot.clip.signature_denominator)]
                        })
                
                track_type = "midi" if (hasattr(track, "has_midi_input") and track.has_midi_input) else "audio"
                tracks_data.append({
                    "index": index,
                    "name": getattr(track, "name", ""),
                    "type": track_type,
                    "clips": clips_data
                })
        except Exception as exc:
            self._log("error", "Failed to compile track state: %s" % exc)

        data = {
            "connected": status == "connected",
            "status": status,
            "updated_at": time.time(),
            "tempo": getattr(self.song(), "tempo", None),
            "track_count": len(self.song().tracks),
            "scene_count": len(self.song().scenes),
            "bridge_version": BRIDGE_VERSION,
            "tracks": tracks_data,
        }
        try:
            composition_state = self._composition_state()
            for track, extra in zip(tracks_data, composition_state.pop('composition_tracks')):
                track.update(extra)
                summaries = track.get('session_clip_summaries') or {}
                for c in track.get('clips', []):
                    s_idx = str(c.get('scene_index'))
                    if s_idx in summaries and 'summary' not in c:
                        c['summary'] = summaries[s_idx]
            data.update(composition_state)
        except Exception as exc:
            data['composition_error'] = str(exc)
        try:
            data['production'] = self._production_state()
            data['capabilities'] = sorted(set(data.get('capabilities', [])) | {'production_v1', 'song_sketch_v1', 'arrangement_copy_v2', 'session_scene_v1'})
            if any(t.get('audio_import_supported') for t in data['production']['tracks']):
                data['capabilities'].append('audio_import_v1')
            if self._production_undo_ready():
                data['capabilities'].append('parameter_undo_v1')
        except Exception as exc:
            data['production_error'] = str(exc)
        with open(STATE_FILE + '.tmp', "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(STATE_FILE + '.tmp', STATE_FILE)

    def _log(self, event_type, message, data=None):
        event = {
            "type": event_type,
            "message": message,
            "data": data or {},
            "created_at": time.time(),
        }
        with open(EVENTS_FILE, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, separators=(",", ":")) + "\n")
        try:
            self.show_message(message)
        except Exception:
            pass
