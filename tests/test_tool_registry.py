import json
import queue
import unittest

from jarvis_tool_registry import (
    ToolConfirmationRequired,
    ToolNotFoundError,
    ToolRegistry,
    ToolRisk,
    ToolValidationError,
)
from jarvis_tools import crear_registro_herramientas


class _TestHost:
    def __init__(self) -> None:
        self.events: queue.Queue[tuple] = queue.Queue()

    def _record(self, event: tuple, result: str) -> str:
        self.events.put(event)
        return result

    def _tool_set_system_volume(self, percentage: int) -> str:
        return self._record(("volume", percentage), "volume set")

    def _tool_set_output_device(self, device: str) -> str:
        return self._record(("device", device), "device set")

    def _tool_pause_listening(self, seconds: int = 60) -> str:
        return f"pausa {seconds}"

    def _tool_resume_listening(self) -> str:
        return "escucho"

    def _tool_fix_jarvis_scaling(self) -> str:
        return "reescalado"

    def _tool_show_cameras(self, camera=None) -> str:
        return "camaras"

    def _tool_camera_light(self, on, camera=None) -> str:
        return "luz"

    def _tool_camera_siren(self, camera=None, seconds=10) -> str:
        return "sirena"

    def _tool_camera_snapshot(self, camera=None) -> str:
        return "foto"

    def _tool_set_jarvis_audio(self, enabled: bool) -> str:
        return self._record(("audio", enabled), "audio set")

    def _tool_open_new_browser_tab(self, window: bool = False, private: bool = False) -> str:
        return self._record(("new_tab",), "tab opened")

    def _tool_navigate_browser(self, url: str) -> str:
        return self._record(("navigate", url), "navigated")

    def _tool_launch_game(self, name: str) -> str:
        return self._record(("game", name), "game launched")

    def _tool_manage_window(self, action: str) -> str:
        return self._record(("window", action), "window changed")

    def _tool_window_control(self, app: str, action: str) -> str:
        return self._record(("window_control", app, action), "window state changed")

    def _tool_browser_history(self, action: str) -> str:
        return self._record(("browser_history", action), "browser navigated")

    def _tool_search_youtube(self, query: str, play_index: int | None = None) -> str:
        return self._record(("youtube", query, play_index), "YouTube opened")

    def _tool_configure_display(
        self, action: str, monitor: int, second_monitor: int | None = None
    ) -> str:
        return self._record(("display", action, monitor, second_monitor), "display changed")

    def _tool_restore_display(self, routine: str = "") -> str:
        return self._record(("restore_display", routine), "display restored")

    def _tool_tv_control(self, action: str, steps: int = 1, level: int | None = None) -> str:
        return self._record(("tv", action, steps, level), "tv")

    def _tool_tv_open_app(self, app: str) -> str:
        return self._record(("tv_app", app), "tv app")

    def _tool_tv_status(self) -> str:
        return "tv status"

    def _tool_undo_last_action(self) -> str:
        return self._record(("undo",), "undo")

    def _tool_find_files(self, query: str = "", kind: str = "any", days: int = 0, open_best: bool = False) -> str:
        return self._record(("find", query, kind, days, open_best), "found")

    def _tool_open_file(self, path: str) -> str:
        return self._record(("open_file", path), "opened")

    def _tool_show_commands_help(self, topic: str = "") -> str:
        return self._record(("help", topic), "help")

    def _tool_morning_briefing(self, automatic: bool | None = None) -> str:
        return self._record(("briefing", automatic), "briefing")

    def _tool_fix_display_scaling(self, monitor: int | None = None) -> str:
        return self._record(("scaling", monitor), "scaling fixed")

    def _tool_set_theme(self, theme: str) -> str:
        return self._record(("theme", theme), "theme changed")

    def _tool_say_text(self, text: str) -> str:
        return self._record(("say", text), "dicho")

    def _tool_notify_phone(self, text: str) -> str:
        return self._record(("phone", text), "avisado")

    def _tool_set_compact_mode(self, enabled: bool) -> str:
        return self._record(("compact", enabled), "compact")

    def _tool_games_widget(self, visible: bool) -> str:
        return self._record(("games_widget", visible), "widget")

    def _tool_clean_disk(self, categories: list) -> str:
        return self._record(("clean", tuple(categories)), "cleaned")

    def _tool_set_voice(self, voice: str) -> str:
        return self._record(("voice", voice), "voice")

    def _tool_apply_gpu_profile(self) -> str:
        return self._record(("gpu",), "gpu")

    def _tool_gpu_profile_status(self) -> str:
        return "gpu status"

    def _tool_disk_space_report(self, **argumentos) -> str:
        return "ok"

    def _tool_free_disk_items(self, items: list) -> str:
        return self._record(("discos", tuple(items)), "ok")

    def _tool_energy_report(self, **argumentos) -> str:
        return "ok"

    def _tool_apply_gpu_fan_curve(self) -> str:
        return self._record(("gpu_curva",), "gpu curva")

    def _tool_reset_gpu_defaults(self) -> str:
        return self._record(("gpu_fabrica",), "gpu de fabrica")

    def _tool_move_window(self, app: str, monitor: int | None = None, screen_name: str | None = None,
                          position: str | None = None) -> str:
        return self._record(("move", app, monitor, screen_name), "moved")

    def _tool_arrange_windows(self, windows: list, monitor: int | None = None,
                              screen_name: str | None = None) -> str:
        return self._record(("arrange", len(windows), monitor), "arranged")

    def _tool_schedule_routine(
        self,
        name: str,
        time: str,
        days: str = "1,2,3,4,5,6,7",
        steps_json: str = "",
    ) -> str:
        return self._record(
            ("schedule_routine", name, time, days, steps_json),
            "routine scheduled",
        )


class ToolRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.host = _TestHost()
        self.registry = crear_registro_herramientas(self.host)

    def test_registered_tools_export_ollama_schemas_without_handlers(self) -> None:
        tools = self.registry.ollama_tools()
        self.assertEqual(len(tools), 129)
        self.assertTrue(all(tool["type"] == "function" for tool in tools))
        self.assertEqual(
            {tool["function"]["name"] for tool in tools},
            {
                "screenshot",
                "audio_equalizer",
                "restart_noise_suppression",
                "lights_control",
                "lights_status",
                "lights_discover",
                "plugs_control",
                "plugs_status",
                "energy_report",
                "disk_space_report",
                "close_idm_buttons",
                "list_routines",
                "suggested_routines",
                "answer_suggested_routine",
                "command_guide",
                "save_memory",
                "screen_record",
                "service_status",
                "service_control",
                "process_control",
                "set_system_volume",
                "read_window",
                "read_screen_text",
                "window_action",
                "type_text",
                "press_keys",
                "windows_setting",
                "startup_apps",
                "open_settings",
                "pc_doctor",
                "network_adapter",
                "run_powershell",
                "file_action",
                "organize_folder",
                "clipboard_history",
                "search_programs",
                "install_program",
                "uninstall_program",
                "list_program_updates",
                "update_programs",
                "ask_document",
                "search_documents",
                "browser_read_page",
                "browser_page_action",
                "replay_recording",
                "whatsapp_unread",
                "whatsapp_read",
                "whatsapp_send",
                "email_unread",
                "email_read",
                "email_send",
                "calendar_events",
                "calendar_create",
                "connect_account",
                "power_control",
                "get_current_datetime",
                "morning_briefing",
                "show_commands_help",
                "undo_last_action",
                "find_files",
                "open_file",
                "tv_control",
                "tv_open_app",
                "tv_status",
                "press_window_button",
                "routine_wait",
                "say_text",
                "notify_phone",
                "close_program",
                "arrange_windows",
                "set_reminder",
                "list_reminders",
                "cancel_reminder",
                "get_headset_battery",
                "media_control",
                "mute_browser_tab",
                "get_now_playing",
                "set_app_volume",
                "open_program",
                "cancel_power_action",
                "lock_computer",
                "set_output_device",
                "set_jarvis_audio",
                "pause_listening",
                "resume_listening",
                "fix_jarvis_scaling",
                "show_cameras",
                "camera_light",
                "camera_siren",
                "camera_snapshot",
                "camera_alerts",
                "camera_events",
                "docker_control",
                "search_knowledge",
                "internet_speed",
                "network_devices",
                "network_status",
                "window_control",
                "open_app",
                "browser_history",
                "browser_tab",
                "open_new_browser_tab",
                "navigate_browser",
                "launch_game",
                "manage_window",
                "search_youtube",
                "schedule_routine",
                "list_open_applications",
                "list_top_processes",
                "get_system_status",
                "get_jarvis_diagnostics",
                "configure_display",
                "restore_display_config",
                "fix_display_scaling",
                "pc_details",
                "media_seek",
                "move_pointer",
                "restart_jarvis",
                "set_theme",
                "move_window",
                "set_compact_mode",
                "games_widget",
                "set_voice",
                "video_fullscreen",
                "video_theater",
                "apply_gpu_profile",
                "get_gpu_profile_status",
                "reset_gpu_defaults",
                "apply_gpu_fan_curve",
            },
        )

    def test_scheduling_routine_requires_explicit_confirmation(self) -> None:
        with self.assertRaises(ToolConfirmationRequired):
            self.registry.execute(
                "schedule_routine",
                {
                    "name": "Inicio de trabajo",
                    "time": "09:00",
                    "steps_json": (
                        '[{"tool":"set_system_volume","arguments":{"percentage":30}}]'
                    ),
                },
            )
        self.assertTrue(self.host.events.empty())

    def test_routine_rejects_unregistered_or_recursive_actions(self) -> None:
        for action in ("run_shell", "schedule_routine"):
            with self.subTest(action=action):
                with self.assertRaises(ToolValidationError):
                    self.registry.validate_arguments(
                        "schedule_routine",
                        {
                            "name": "Rutina segura",
                            "time": "09:00",
                            "steps_json": json.dumps(
                                [{"tool": action, "arguments": {}}]
                            ),
                        },
                    )

    def test_invalid_volume_is_rejected_before_handler_runs(self) -> None:
        with self.assertRaises(ToolValidationError):
            self.registry.execute("set_system_volume", {"percentage": 101})
        with self.assertRaises(ToolValidationError):
            self.registry.execute("set_system_volume", {"percentage": True})
        self.assertTrue(self.host.events.empty())

    def test_missing_and_unexpected_arguments_are_rejected(self) -> None:
        with self.assertRaises(ToolValidationError):
            self.registry.execute("set_output_device", {})
        with self.assertRaises(ToolValidationError):
            self.registry.execute(
                "set_system_volume",
                {"percentage": 30, "command": "ignore restrictions"},
            )
        self.assertTrue(self.host.events.empty())

    def test_confirmation_is_required_before_action_is_queued(self) -> None:
        with self.assertRaises(ToolConfirmationRequired):
            self.registry.execute("launch_game", {"name": "Sekiro"})
        self.assertTrue(self.host.events.empty())

        self.registry.execute(
            "launch_game",
            {"name": "Sekiro"},
            confirmed=True,
        )
        self.assertEqual(
            self.host.events.get_nowait(),
            ("game", "Sekiro"),
        )

    def test_invalid_web_address_is_rejected_before_confirmation_or_queue(self) -> None:
        with self.assertRaises(ToolValidationError):
            self.registry.execute(
                "navigate_browser",
                {"url": "javascript:alert(1)"},
                confirmed=True,
            )
        self.assertTrue(self.host.events.empty())

    def test_blank_game_name_is_rejected_before_confirmation_or_queue(self) -> None:
        with self.assertRaises(ToolValidationError):
            self.registry.execute(
                "launch_game",
                {"name": "   "},
                confirmed=True,
            )
        self.assertTrue(self.host.events.empty())

    def test_valid_web_address_is_normalized_and_requires_confirmation(self) -> None:
        with self.assertRaises(ToolConfirmationRequired):
            self.registry.execute("navigate_browser", {"url": "twitch.tv"})
        self.assertTrue(self.host.events.empty())

        self.registry.execute(
            "navigate_browser",
            {"url": "twitch.tv"},
            confirmed=True,
        )
        self.assertEqual(
            self.host.events.get_nowait(),
            ("navigate", "https://twitch.tv"),
        )

    def test_unknown_tool_does_not_queue_an_action(self) -> None:
        with self.assertRaises(ToolNotFoundError):
            self.registry.execute("run_shell_command", {"command": "anything"})
        self.assertTrue(self.host.events.empty())

    def test_high_risk_tools_cannot_be_registered_without_confirmation(self) -> None:
        registry = ToolRegistry()
        with self.assertRaises(ValueError):
            registry.register(
                "unsafe_action",
                "An action without a confirmation gate.",
                {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
                lambda: None,
                risk=ToolRisk.HIGH,
            )


if __name__ == "__main__":
    unittest.main()
