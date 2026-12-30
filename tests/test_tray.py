"""Tests du menu Ubuntu sans session graphique ni périphériques audio."""
import unittest
from unittest.mock import Mock

from zaudio import GLib, UbuntuTray


class TrayTest(unittest.TestCase):
    def setUp(self):
        # Évite l'enregistrement de l'icône sur le bus de la session utilisateur.
        self.tray = UbuntuTray.__new__(UbuntuTray)
        self.tray.revision = 1
        self.tray._device_ids = {}
        self.app = self.tray.app = Mock()
        self.app.presets = {}
        self.app.eq_switch.get_active.return_value = True
        self.app.sinks = [("speaker", "Enceintes", 1), ("usb", "Casque", 2)]
        self.app.sources = [("one", "Micro", 3), ("two", "Micro", 4)]
        self.app.target_sink = "speaker"
        self.app.target_source = "two"
        self.app.master_volume = 75

    def call(self, method, signature, *args):
        reply = Mock()
        self.tray._menu_call(None, None, None, None, method, GLib.Variant(signature, args), reply)
        result = reply.return_value.call_args.args[0]
        return result.unpack() if result is not None else None

    def layout(self, parent=0, depth=-1):
        return self.call("GetLayout", "(iias)", parent, depth, [])[1][2]

    def test_open_does_not_rebuild_submenu(self):
        submenus = {p["label"]: i for i, p, _ in self.layout()
                    if p.get("children-display") == "submenu"}
        self.assertEqual(set(submenus), {"Sortie audio", "Source micro"})
        for parent in (0, *submenus.values()):
            self.assertEqual(self.call("AboutToShow", "(i)", parent), (False,))
            self.assertTrue(self.layout(parent, 1))

    def test_volume_follows_microphone_without_mute(self):
        labels = [props.get("label") for _, props, _ in self.layout()]
        self.assertNotIn("Muet", labels)
        self.assertEqual(labels[labels.index("Source micro") + 1], "Régler le volume… 75 %")
        self.tray._handle_click(22)
        self.app.on_master_mute.assert_not_called()

    def test_volume_action_opens_slider(self):
        for level in (0, 75, 150):
            self.app.master_volume = level
            _, props, children = self.call("GetLayout", "(iias)", 9, -1, [])[1]
            self.assertEqual(children, [])
            self.assertEqual(props["label"], f"Régler le volume… {level} %")
        self.tray._handle_click(9, "test")
        self.app.show_volume_slider.assert_called_once_with("test")
        self.app.master_scale.set_value.assert_not_called()

    def test_native_slider_targets_only_the_selected_output(self):
        _, props, _ = self.call("GetLayout", "(iias)", 9, 0, [])[1]
        self.assertEqual(props["x-bcs-volume"], ("speaker", 75))

        def drag(target, pct):
            data = GLib.Variant("(si)", (target, pct))
            self.call("Event", "(isvu)", 9, "x-bcs-set-volume", data, 0)

        drag("speaker", 42)
        self.app.master_scale.set_value.assert_called_once_with(42)
        self.app.master_scale.reset_mock()
        self.app.target_sink = "usb"
        drag("speaker", 125)
        drag("usb", 151)
        drag("usb", -1)
        self.app.master_scale.set_value.assert_not_called()
        drag("usb", 150)
        self.app.master_scale.set_value.assert_called_once_with(150)

    def test_volume_bounds_and_disconnected_output(self):
        for current, delta, expected in ((2, -5, 0), (148, 5, 150)):
            self.app.master_volume = current
            self.tray._adjust_volume(delta)
            self.app.master_scale.set_value.assert_called_with(expected)
        self.app.sinks.pop(0)
        self.tray._handle_click(9)
        self.app.show_volume_slider.assert_not_called()
        self.assertFalse(self.call("GetLayout", "(iias)", 9, 0, [])[1][1]["enabled"])

    def test_volume_update_keeps_menu_open(self):
        self.tray.active = True
        self.tray.bus = Mock()
        self.app.master_volume = 82
        self.tray.notify_volume()
        self.tray.bus.emit_signal.assert_called_once()
        _, _, _, signal, payload = self.tray.bus.emit_signal.call_args.args
        self.assertEqual(signal, "ItemsPropertiesUpdated")
        updated = dict(payload.unpack()[0])
        self.assertNotIn("children-display", updated[9])
        self.assertIn("82 %", updated[9]["label"])
        self.assertEqual(set(updated), {9})

    def test_only_vertical_scroll_changes_volume(self):
        def scroll(delta, direction):
            params = GLib.Variant("(is)", (delta, direction))
            self.tray._sni_call(None, None, None, None, "Scroll", params, Mock())

        scroll(1, "horizontal")
        self.app.master_scale.set_value.assert_not_called()
        scroll(-1, "vertical")
        self.app.master_scale.set_value.assert_called_with(76)
        scroll(1, "vertical")
        self.app.master_scale.set_value.assert_called_with(74)

    def test_mics_with_identical_labels(self):
        mics = self.layout(5)
        self.assertEqual([p["toggle-state"] for _, p, _ in mics], [0, 1])
        self.assertNotEqual(mics[0][1]["label"], mics[1][1]["label"])
        self.tray._handle_click(mics[0][0])
        self.app.select_input.assert_called_once_with(0)

    def test_device_names_are_compact_only_in_tray(self):
        hdmi = "AD104 High Definition Audio Controller Stéréo numérique (HDMI)"
        usb = "fifine SC3 Stéréo analogique"
        self.app.sinks = [("speaker", hdmi, 1), ("usb", usb, 2), ("bt", "WH-CH720N", 3)]
        self.app.sources = [("one", usb, 4)]
        self.assertEqual([p["label"] for _, p, _ in self.layout(4)],
                         ["AD104 (HDMI)", "fifine SC3", "WH-CH720N"])
        self.assertEqual(self.layout(5)[0][1]["label"], "fifine SC3")
        self.assertEqual(self.app.sinks[0][1], hdmi)
        self.assertEqual(self.app.sources[0][1], usb)

    def test_long_name_preserves_port_and_selection(self):
        name = "Wide monitor " * 12
        self.app.sinks = [("speaker", name + "(HDMI 1)", 1), ("usb", name + "(HDMI 2)", 2)]
        outputs = self.layout(4)
        for i, (_, props, _) in enumerate(outputs, 1):
            self.assertIn("…", props["label"])
            self.assertTrue(props["label"].endswith(f"(HDMI {i})"))
        self.tray._handle_click(outputs[1][0])
        self.app.select_output.assert_called_once_with(1)

    def test_click_after_hotplug(self):
        speakers, headset = self.layout(4)
        self.app.sinks.pop(0)
        self.assertEqual(self.layout(4)[0][0], headset[0])
        self.tray._handle_click(speakers[0])
        self.app.select_output.assert_not_called()
        self.tray._handle_click(headset[0])
        self.app.select_output.assert_called_once_with(0)
        self.app.sinks.clear()
        self.assertFalse(self.layout(4)[0][1]["enabled"])
