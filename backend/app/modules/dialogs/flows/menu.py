from app.core.constants import DEFAULT_BANNER_NAME
from app.core.enums import ButtonLinkType, DialogFlow
from app.modules.dialogs import catalog


def register_menu_metadata() -> None:
    # idempotent: app.telegram.routers.menu.catalog.register_menu_catalog()
    # calls it on every entry
    if catalog.has_window("menu.main"):
        return

    catalog.register_action_key("get_trial")
    catalog.register_action_key("delete_device")
    catalog.register_action_key("clear_device_name")
    catalog.register_action_key("delete_all_devices")
    catalog.register_action_key("reissue_subscription")
    for key in (
        "purchase_new",
        "open_subscriptions",
        "open_connect",
        "open_devices",
        "devices_back",
        "promocode",
        "legal_documents",
        "show_connect_problem",
        "saved_methods",
    ):
        catalog.register_action_key(key)

    catalog.register_condition("trial_available", lambda data: bool(data.get("trial_available")))
    catalog.register_condition(
        "trial_paid_available", lambda data: bool(data.get("trial_paid_available"))
    )
    catalog.register_condition("has_device_limit", lambda data: bool(data.get("has_device_limit")))
    # one visibility_condition per button, so both checks fold into this one
    catalog.register_condition(
        "connectable", lambda data: bool(data.get("connectable")) and bool(data.get("connect_url"))
    )
    catalog.register_condition("has_devices", lambda data: bool(data.get("has_devices")))
    catalog.register_condition("device_has_name", lambda data: bool(data.get("device_has_name")))
    catalog.register_condition(
        "has_subscriptions", lambda data: data.get("subscriptions_count", 0) > 0
    )
    # max one subscription: connect and devices sit in the menu, "Subscription"
    # opens its card; otherwise "My subscriptions" opens the list
    catalog.register_condition(
        "single_connectable",
        lambda data: bool(data.get("single_subscription"))
        and bool(data.get("connectable"))
        and bool(data.get("connect_url")),
    )
    # several allowed: one working subscription links straight to it, more open a choice
    catalog.register_condition(
        "menu_connectable",
        lambda data: bool(data.get("connectable"))
        and bool(data.get("connect_url"))
        and (bool(data.get("single_subscription")) or data.get("connectable_count", 0) == 1),
    )
    catalog.register_condition(
        "multi_connect_choice",
        lambda data: not data.get("single_subscription") and data.get("connectable_count", 0) > 1,
    )
    catalog.register_condition(
        "single_device_limit",
        lambda data: bool(data.get("single_subscription")) and bool(data.get("has_device_limit")),
    )
    catalog.register_condition(
        "single_has_subscription",
        lambda data: bool(data.get("single_subscription"))
        and data.get("subscriptions_count", 0) > 0,
    )
    catalog.register_condition(
        "multi_has_subscriptions",
        lambda data: not data.get("single_subscription") and data.get("subscriptions_count", 0) > 0,
    )
    # the menu's subscription exists but doesn't work: the warning stands where "Connect" would
    catalog.register_condition(
        "single_connect_problem",
        lambda data: bool(data.get("single_subscription")) and bool(data.get("connect_problem")),
    )
    catalog.register_condition("can_purchase", lambda data: bool(data.get("can_purchase")))
    # with several subscriptions allowed, buying moves into "My subscriptions"
    # once there is one to list
    catalog.register_condition(
        "menu_can_purchase",
        lambda data: bool(data.get("can_purchase"))
        and (bool(data.get("single_subscription")) or data.get("subscriptions_count", 0) == 0),
    )
    catalog.register_condition("referral_enabled", lambda data: bool(data.get("referral_enabled")))
    catalog.register_condition("legal_available", lambda data: bool(data.get("legal_available")))
    catalog.register_condition(
        "has_saved_methods", lambda data: bool(data.get("has_saved_methods"))
    )
    catalog.register_condition(
        "cabinet_available", lambda data: bool(data.get("cabinet_available"))
    )
    catalog.register_condition("support_available", lambda data: bool(data.get("support_url")))
    # staff-only links (the dashboard and the like); staff includes the owner
    catalog.register_condition("is_staff", lambda data: bool(data.get("is_staff")))
    catalog.register_condition("is_owner", lambda data: bool(data.get("is_owner")))

    # the first working subscription's, else the first active one's
    catalog.register_variable(
        "subscription_url", lambda data: data.get("connect_url", ""), category="subscription"
    )
    catalog.register_variable(
        "cabinet_url", lambda data: data.get("cabinet_url", ""), category="other"
    )
    # LIMITED, EXPIRED or DISABLED for a menu subscription that doesn't work, empty otherwise
    catalog.register_variable(
        "subscription_problem",
        lambda data: data.get("connect_problem", ""),
        category="subscription",
    )
    catalog.register_variable("user_name", lambda data: data.get("name", ""), category="user")
    catalog.register_variable("user_points", lambda data: data.get("points", ""), category="user")
    catalog.register_variable("user_id", lambda data: data.get("telegram_id", ""), category="user")
    catalog.register_variable(
        "user_bonus_days", lambda data: data.get("bonus_days", 0), category="user"
    )
    catalog.register_variable(
        "user_discount", lambda data: data.get("discount", ""), category="user"
    )
    catalog.register_variable(
        "subscriptions_count", lambda data: data.get("subscriptions_count", 0), category="user"
    )
    catalog.register_variable(
        "trial_price", lambda data: data.get("trial_price", ""), category="user"
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.main",
            flow=DialogFlow.MENU,
            text_keys=("msg-main-menu",),
            banner_name=DEFAULT_BANNER_NAME,
            # rendered with the bot's translator, so only menu_getter has them
            text_variables=(
                "subscription_status",
                "subscription_traffic_limit",
                "subscription_device_limit",
                "subscription_expire_at",
                "subscription_expire_at_local",
                "subscription_expire_at_unix",
                "subscription_is_unlimited",
                "subscription_block",
            ),
            buttons=(
                catalog.CatalogButton(
                    key="connect",
                    text_key="btn-menu.connect",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.URL,
                    url_value="${subscription_url}",
                    visibility_condition="menu_connectable",
                ),
                catalog.CatalogButton(
                    key="connect_choice",
                    text_key="btn-menu.connect-choice",
                    row=0,
                    column=2,
                    link_type=ButtonLinkType.ACTION,
                    action_key="open_connect",
                    visibility_condition="multi_connect_choice",
                ),
                catalog.CatalogButton(
                    key="connect_problem",
                    text_key="btn-menu.connect-not-available",
                    row=0,
                    column=1,
                    link_type=ButtonLinkType.ACTION,
                    action_key="show_connect_problem",
                    visibility_condition="single_connect_problem",
                ),
                catalog.CatalogButton(
                    key="trial",
                    text_key="btn-menu.trial",
                    row=1,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="get_trial",
                    visibility_condition="trial_available",
                ),
                catalog.CatalogButton(
                    key="trial_paid",
                    text_key="btn-menu.trial-paid",
                    row=1,
                    column=1,
                    link_type=ButtonLinkType.ACTION,
                    action_key="get_trial",
                    visibility_condition="trial_paid_available",
                ),
                catalog.CatalogButton(
                    key="devices",
                    text_key="btn-menu.devices",
                    row=2,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="open_devices",
                    visibility_condition="single_device_limit",
                ),
                catalog.CatalogButton(
                    key="subscription",
                    required=True,
                    text_key="btn-menu.subscription",
                    row=2,
                    column=1,
                    link_type=ButtonLinkType.ACTION,
                    action_key="open_subscriptions",
                    visibility_condition="single_has_subscription",
                ),
                catalog.CatalogButton(
                    key="subscriptions",
                    required=True,
                    text_key="btn-menu.subscriptions",
                    row=2,
                    column=2,
                    link_type=ButtonLinkType.ACTION,
                    action_key="open_subscriptions",
                    visibility_condition="multi_has_subscriptions",
                ),
                catalog.CatalogButton(
                    key="purchase",
                    required=True,
                    text_key="btn-menu.purchase",
                    row=3,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="purchase_new",
                    visibility_condition="menu_can_purchase",
                ),
                catalog.CatalogButton(
                    key="saved_methods",
                    text_key="btn-menu.saved-methods",
                    row=4,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="saved_methods",
                    visibility_condition="has_saved_methods",
                ),
                catalog.CatalogButton(
                    key="promocode",
                    text_key="btn-menu.promocode",
                    row=5,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="promocode",
                ),
                catalog.CatalogButton(
                    key="referrals",
                    text_key="btn-menu.referrals",
                    row=5,
                    column=1,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="referrals.main",
                    visibility_condition="referral_enabled",
                ),
                catalog.CatalogButton(
                    key="legal",
                    text_key="btn-menu.legal",
                    row=6,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="legal_documents",
                    visibility_condition="legal_available",
                ),
                catalog.CatalogButton(
                    key="support",
                    text_key="btn-menu.support",
                    row=6,
                    column=1,
                    link_type=ButtonLinkType.URL,
                    url_value="${support_url}",
                    visibility_condition="support_available",
                ),
                catalog.CatalogButton(
                    key="cabinet",
                    text_key="btn-menu.web-cabinet",
                    row=7,
                    column=0,
                    link_type=ButtonLinkType.WEB_APP,
                    url_value="${cabinet_url}",
                    visibility_condition="cabinet_available",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.devices",
            flow=DialogFlow.MENU,
            text_keys=("msg-menu-devices",),
            banner_name=DEFAULT_BANNER_NAME,
            text_variables=("devices_current", "devices_max"),
            buttons=(
                catalog.CatalogButton(
                    key="delete_all",
                    text_key="btn-devices.delete-all",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device_confirm_delete_all",
                    visibility_condition="has_devices",
                ),
                catalog.CatalogButton(
                    key="reissue",
                    text_key="btn-devices.reissue",
                    row=1,
                    column=0,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device_confirm_reissue",
                ),
                catalog.CatalogButton(
                    key="back",
                    required=True,
                    text_key="btn-back.general",
                    row=2,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="devices_back",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.device",
            flow=DialogFlow.MENU,
            text_keys=("msg-menu-device",),
            banner_name=DEFAULT_BANNER_NAME,
            text_variables=(
                "device_name",
                "device_model",
                "device_system",
                "device_app",
                "device_created_at",
                "device_created_at_local",
                "device_created_at_unix",
            ),
            buttons=(
                catalog.CatalogButton(
                    key="rename",
                    text_key="btn-devices.rename",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device_rename",
                ),
                catalog.CatalogButton(
                    key="delete",
                    text_key="btn-devices.delete",
                    row=0,
                    column=1,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device_confirm_delete",
                ),
                catalog.CatalogButton(
                    key="back",
                    required=True,
                    text_key="btn-back.general",
                    row=1,
                    column=0,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.devices",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.device_rename",
            flow=DialogFlow.MENU,
            text_keys=("msg-menu-device-rename",),
            banner_name=DEFAULT_BANNER_NAME,
            text_variables=("device_name", "device_name_max_length"),
            buttons=(
                catalog.CatalogButton(
                    key="clear_name",
                    text_key="btn-devices.clear-name",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="clear_device_name",
                    visibility_condition="device_has_name",
                ),
                catalog.CatalogButton(
                    key="back",
                    required=True,
                    text_key="btn-back.general",
                    row=1,
                    column=0,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.device_confirm_delete",
            flow=DialogFlow.MENU,
            text_keys=("msg-menu-devices-confirm-delete",),
            banner_name=DEFAULT_BANNER_NAME,
            buttons=(
                catalog.CatalogButton(
                    key="confirm_delete",
                    required=True,
                    text_key="btn-devices.confirm-delete",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="delete_device",
                ),
                catalog.CatalogButton(
                    key="back",
                    required=True,
                    text_key="btn-back.general",
                    row=0,
                    column=1,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.device",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.device_confirm_delete_all",
            flow=DialogFlow.MENU,
            text_keys=(
                "msg-menu-devices-confirm-delete-all",
                "msg-menu-devices-confirm-delete-all-keep-link",
            ),
            banner_name=DEFAULT_BANNER_NAME,
            buttons=(
                catalog.CatalogButton(
                    key="confirm_delete_all",
                    required=True,
                    text_key="btn-devices.confirm-delete",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="delete_all_devices",
                ),
                catalog.CatalogButton(
                    key="back",
                    required=True,
                    text_key="btn-back.general",
                    row=0,
                    column=1,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.devices",
                ),
            ),
        )
    )

    catalog.register_window(
        catalog.CatalogWindow(
            key="menu.device_confirm_reissue",
            flow=DialogFlow.MENU,
            text_keys=("msg-menu-devices-confirm-reissue",),
            banner_name=DEFAULT_BANNER_NAME,
            buttons=(
                catalog.CatalogButton(
                    key="confirm_reissue",
                    required=True,
                    text_key="btn-devices.confirm-reissue",
                    row=0,
                    column=0,
                    link_type=ButtonLinkType.ACTION,
                    action_key="reissue_subscription",
                ),
                catalog.CatalogButton(
                    key="cancel",
                    required=True,
                    text_key="btn-devices.cancel-reissue",
                    row=0,
                    column=1,
                    link_type=ButtonLinkType.NAVIGATE,
                    target_window_key="menu.devices",
                ),
            ),
        )
    )
