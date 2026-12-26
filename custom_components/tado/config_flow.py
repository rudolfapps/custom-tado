"""Config flow for the Tado app-client fork (Authorization-Code + PKCE login).

Upstream uses the third-party OAuth client's device-code flow. This fork uses
the first-party app client, which does not support device-code, so sign-in is
Authorization-Code + PKCE: we show the user a sign-in link, they log in, the
browser redirects to a custom-scheme URL carrying the code, and they paste it
back here. The same flow serves new installs, automatic reauth (token chain
broken) and the manual "Reconfigure" action.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import probatio
from PyTado.exceptions import TadoException
from PyTado.interface import Tado

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

# Importing _app_client applies the first-party app-client patch to PyTado.
from . import _app_client  # noqa: F401
from ._app_client import APP_USER_AGENT, build_authorize_url, exchange_code
from .const import (
    CONF_FALLBACK,
    CONF_REFRESH_TOKEN,
    CONST_OVERLAY_TADO_DEFAULT,
    CONST_OVERLAY_TADO_OPTIONS,
    DOMAIN,
)
from .coordinator import TadoConfigEntry

_LOGGER = logging.getLogger(__name__)


class TadoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Tado using the app client + PKCE."""

    VERSION = 2

    # Carried across the two parts of the login step (show form -> submit code).
    _authorize_url: str | None = None
    _verifier: str | None = None
    _state: str | None = None

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Automatic reauth (triggered when the token chain breaks)."""
        return await self.async_step_user()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manual 'Reconfigure' from the integration menu: re-run the login."""
        return await self.async_step_user()

    async def async_step_homekit(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle HomeKit discovery."""
        await self._async_handle_discovery_without_unique_id()
        return await self.async_step_homekit_confirm()

    async def async_step_homekit_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm HomeKit discovery, then start the login."""
        if user_input is None:
            return self.async_show_form(step_id="homekit_confirm")
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the PKCE sign-in form and handle the pasted redirect/code."""
        errors: dict[str, str] = {}

        if user_input is None:
            (
                self._authorize_url,
                self._verifier,
                self._state,
            ) = await self.hass.async_add_executor_job(build_authorize_url)
            return self._login_form()

        try:
            refresh_token = await self.hass.async_add_executor_job(
                exchange_code, user_input["code"], self._verifier, self._state
            )
        except Exception as err:  # noqa: BLE001 - any failure is shown on the form
            _LOGGER.warning("Tado PKCE code exchange failed: %s", err)
            errors["base"] = "could_not_authenticate"
            return self._login_form(errors)

        def _get_me() -> dict[str, Any]:
            tado = Tado(saved_refresh_token=refresh_token, user_agent=APP_USER_AGENT)
            return tado.get_me()

        try:
            tado_me = await self.hass.async_add_executor_job(_get_me)
        except TadoException as err:
            _LOGGER.warning("Tado connection after login failed: %s", err)
            errors["base"] = "cannot_connect"
            return self._login_form(errors)

        if "homes" not in tado_me or not tado_me["homes"]:
            return self.async_abort(reason="no_homes")
        home = tado_me["homes"][0]
        if home.get("generation", "").lower() == "line_x":
            return self.async_abort(reason="tado_x_unsupported")

        await self.async_set_unique_id(str(home["id"]))

        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="reauth_account_mismatch")
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data={CONF_REFRESH_TOKEN: refresh_token},
            )
        if self.source == SOURCE_RECONFIGURE:
            self._abort_if_unique_id_mismatch(reason="reauth_account_mismatch")
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(),
                data={CONF_REFRESH_TOKEN: refresh_token},
            )

        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=home["name"], data={CONF_REFRESH_TOKEN: refresh_token}
        )

    @callback
    def _login_form(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        """Render the sign-in form (link + paste box)."""
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema({probatio.Required("code"): str}),
            description_placeholders={"authorize_url": self._authorize_url or ""},
            errors=errors or {},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: TadoConfigEntry,
    ) -> OptionsFlowHandler:
        """Get the options flow for this handler."""
        return OptionsFlowHandler()


class OptionsFlowHandler(OptionsFlow):
    """Handle an option flow for Tado."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle options flow."""
        if user_input:
            result = self.async_create_entry(data=user_input)
            await self.hass.config_entries.async_reload(self.config_entry.entry_id)
            return result

        data_schema = probatio.Schema(
            {
                probatio.Optional(
                    CONF_FALLBACK,
                    default=self.config_entry.options.get(
                        CONF_FALLBACK, CONST_OVERLAY_TADO_DEFAULT
                    ),
                ): probatio.In(CONST_OVERLAY_TADO_OPTIONS),
            }
        )
        return self.async_show_form(step_id="init", data_schema=data_schema)
