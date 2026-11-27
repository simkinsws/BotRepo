"""Two-way binding between the existing Qt widgets and the SettingsModel (UI architecture phase 3).

- widget -> model: on the widget's change signal (synchronous), so the model always equals what the widget shows.
- model -> widget: when another source changed the model, the widget is set. Its own signal then sets the same
  value back, which is a no-op, so there is no loop. Today the widgets are the only writers.
- The binding ends when the widget is destroyed."""
import logging

log = logging.getLogger("msbot.settings")

KINDS = {
    #            read                       write                                                   signal
    "combo_data": (lambda w: w.currentData(), lambda w, v: w.setCurrentIndex(max(0, w.findData(v))), "currentIndexChanged"),
    "check": (lambda w: w.isChecked(), lambda w, v: w.setChecked(v), "toggled"),
    "spin": (lambda w: w.value(), lambda w, v: w.setValue(v), "valueChanged"),
    "text": (lambda w: w.text(), lambda w, v: w.setText(v), "textChanged"),
}


def bind(model, name, widget, kind):
    read, write, signal = KINDS[kind]
    model.set(name, read(widget), source=widget)                   # the widget's current value is the truth

    def from_widget(*_):
        try:
            model.set(name, read(widget), source=widget)
        except ValueError as e:                                     # cannot happen with the widgets' own ranges
            log.warning("setting %s not taken from the widget: %s", name, e)

    def from_model(n, v, source):
        if n == name and source is not widget and read(widget) != v:
            write(widget, v)

    getattr(widget, signal).connect(from_widget)
    token = model.subscribe(from_model)
    widget.destroyed.connect(lambda *_: model.unsubscribe(token))
    return token
