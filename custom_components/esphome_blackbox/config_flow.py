"""Config flow: nothing to enter. Options: level, excluded nodes, Repair."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_EXCLUDED,
    CONF_LOG_LEVEL,
    CONF_THRESHOLD,
    CONF_WINDOW_MINUTES,
    DEFAULT_LOG_LEVEL,
    DEFAULT_THRESHOLD,
    DEFAULT_WINDOW_MINUTES,
    DOMAIN,
    ESPHOME_DOMAIN,
    LOG_LEVELS,
)


class BlackboxConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry for the whole fleet."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="ESPHome Blackbox", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BlackboxOptionsFlow()


class BlackboxOptionsFlow(OptionsFlow):
    """Log level, nodes to leave alone, and when to raise a Repair."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        options = self.config_entry.options
        nodes = [
            selector.SelectOptionDict(value=entry.entry_id, label=entry.title)
            for entry in self.hass.config_entries.async_entries(ESPHOME_DOMAIN)
        ]
        known = {node["value"] for node in nodes}
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_LOG_LEVEL,
                    default=options.get(CONF_LOG_LEVEL, DEFAULT_LOG_LEVEL),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=list(LOG_LEVELS),
                        translation_key=CONF_LOG_LEVEL,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_EXCLUDED,
                    default=[e for e in options.get(CONF_EXCLUDED, []) if e in known],
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=nodes,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_THRESHOLD,
                    default=options.get(CONF_THRESHOLD, DEFAULT_THRESHOLD),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=2, max=50, step=1, mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_WINDOW_MINUTES,
                    default=options.get(CONF_WINDOW_MINUTES, DEFAULT_WINDOW_MINUTES),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5,
                        max=1440,
                        step=5,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
