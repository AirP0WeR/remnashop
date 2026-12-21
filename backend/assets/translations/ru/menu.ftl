msg-main-menu =
    <b>👤 Профиль</b>:
    <blockquote>
    • <b>ID</b>: <code>{ $user_id }</code>
    • <b>Имя</b>: { $user_name }
    • <b>Скидка</b>: { $user_discount }%
    </blockquote>

    { $subscription_block }
frg-menu-subscription =
    { $is_trial ->
        [1] <b>🎁 Пробная подписка</b>:
       *[0] <b>💳 Подписка</b>:
    }
    { $status ->
        [ACTIVE]
            <blockquote>
            • <b>Лимит трафика</b>: { $traffic_limit }
            • <b>Лимит устройств</b>: { $device_limit }
            • <b>Действует до</b>: { $expire_at_local }
            </blockquote>
        [EXPIRED]
            <blockquote>
            • Срок действия истёк.
            { $grace }

            <i>{ $is_trial ->
                [0] Ваша подписка истекла. Продлите её, чтобы продолжить пользоваться сервисом!
               *[1] Ваш бесплатный пробный период закончился. Оформите подписку, чтобы продолжить пользоваться сервисом!
            }</i>
            </blockquote>
        [LIMITED]
            <blockquote>
            • Ваш трафик израсходован.

            <i>{ $is_trial ->
                [0] { $traffic_strategy ->
                    [NO_RESET] Продлите подписку, чтобы сбросить трафик и продолжить пользоваться сервисом!
                   *[RESET] Трафик восстановится в начале следующего периода. Вы также можете продлить подписку, чтобы сбросить трафик.
                }
               *[1] { $traffic_strategy ->
                    [NO_RESET] Оформите подписку, чтобы продолжить пользоваться сервисом!
                   *[RESET] Трафик восстановится в начале следующего периода. Вы также можете оформить подписку, чтобы пользоваться сервисом без ограничений.
                }
            }</i>
            </blockquote>
       *[DISABLED]
            <blockquote>
            • Ваша подписка отключена.

            <i>Свяжитесь с поддержкой для выяснения причины!</i>
            </blockquote>
    }

    Ещё подписок: { $extra_count } — смотрите «Мои подписки».
frg-menu-no-subscription =
    <blockquote>
    У вас нет оформленной подписки.

    <i>{ $trial_available ->
        [1] 🎁 Для вас доступен бесплатный пробник — нажмите кнопку ниже, чтобы его получить.
       *[0] { $trial_paid ->
            [1] 🚀 Попробуйте сервис за { $trial_price } — нажмите кнопку ниже.
           *[0] ↘️ Чтобы купить доступ, нажмите «Купить подписку».
        }
    }</i>
    </blockquote>
frg-subscription-status = { $status ->
        [ACTIVE] Активна
        [LIMITED] Трафик исчерпан
        [EXPIRED] Истекла
        [DISABLED] Отключена
        [DELETED] Удалена
       *[other] { $status }
    }
frg-subscription-unlimited = Безлимит
frg-subscription-grace = • Льготный период{ $grace_until ->
        [none] {""}
       *[other] {" "}до { $grace_until }
    }
frg-subscription-card-grace = • <b>Льготный период</b>{ $grace_until ->
        [none] {""}
       *[other] {" "}до { $grace_until }
    }
frg-subscription-card-hold = • <b>Отключена до</b>: { $until }
    { $reason ->
        [TORRENT] Мы заметили торрент-трафик — он запрещён правилами сервиса.
        [SHARING] Мы заметили, что подписка используется на слишком большом числе устройств в обход ограничения.
        [ABUSE] Мы заметили нарушение правил сервиса.
        [PAYMENT_REVIEW] Мы проверяем ваш платёж.
       *[other] { $reason }
    }
    <i>{ $comment }</i>
frg-subscription-traffic-limit = { $traffic_limit } ГБ
msg-window-gone = Этот экран больше недоступен.
msg-start-welcome = Добро пожаловать!
msg-paysupport = Чтобы запросить возврат средств, напишите в поддержку.
msg-menu-devices = Ваши устройства ({ $devices_max ->
    [0] { $devices_current }
   *[other] { $devices_current }/{ $devices_max }
})
msg-menu-device =
    <b>{ $device_name }</b>
    Модель: { $device_model }
    Система: { $device_system }
    Приложение: { $device_app }
    Подключено: { $device_created_at_local }
msg-menu-device-rename = Отправьте новое имя для «{ $device_name }» — до { $device_name_max_length } символов.
msg-menu-devices-confirm-delete = Удалить это устройство?
msg-menu-devices-confirm-delete-all = Удалить все устройства? Ссылка подключения сменится, все устройства потеряют доступ — каждое придётся подключать заново по новой ссылке.
msg-menu-devices-confirm-delete-all-keep-link = Удалить все устройства? Они отключатся, а ссылка подключения останется прежней. Чтобы подключиться снова, обновите подписку в приложении.
msg-menu-devices-confirm-reissue = Перевыпустить ссылку подключения? Старая ссылка перестанет работать.

btn-menu =
    .connect = Подключиться
    .connect-icon = 🚀
    .connect-choice = Подключиться
    .connect-choice-icon = 🚀
    .connect-not-available = { $subscription_problem ->
        [LIMITED] ПРЕВЫШЕН ЛИМИТ ТРАФИКА
        [EXPIRED] СРОК ДЕЙСТВИЯ ИСТЁК
       *[other] ВАША ПОДПИСКА НЕ РАБОТАЕТ
    }
    .connect-not-available-icon = ⚠️
    .trial = Попробовать бесплатно
    .trial-icon = 🎁
    .trial-paid = Пробный период — { $trial_price }
    .trial-paid-icon = 🚀
    .devices = Устройства
    .devices-icon = 📱
    .support = Поддержка
    .support-icon = 🆘
    .web-cabinet = Веб-кабинет
    .web-cabinet-icon = 🌐
    .subscription = Подписка
    .subscription-icon = 💳
    .subscriptions = Мои подписки
    .subscriptions-icon = 💳
    .purchase = Купить подписку
    .purchase-icon = 💸
    .promocode = Промокод
    .promocode-icon = 🎟
    .referrals = Рефералы
    .referrals-icon = 👥
    .legal = Документы
    .legal-icon = 📄
    .saved-methods = Сохранённые способы оплаты
    .saved-methods-icon = 💳

btn-legal =
    .OFFER = Публичная оферта
    .USER_AGREEMENT = Пользовательское соглашение
    .PRIVACY_POLICY = Политика конфиденциальности
    .PERSONAL_DATA_CONSENT = Согласие на обработку данных
    .RECURRING_TERMS = Условия автоплатежей

msg-legal-list = Правовые документы. Выберите, какой прочитать.
msg-legal-gate =
    <b>Перед началом работы</b>
    Чтобы пользоваться ботом, ознакомьтесь с документами ниже и примите их.
msg-legal-gate-update =
    <b>Мы обновили документы</b>
    Посмотрите новую редакцию и примите её, чтобы продолжить.

msg-legal-gate-consent =
    <b>Согласие на обработку персональных данных</b>
    Чтобы продолжить, прочитайте согласие и подтвердите его.

btn-legal-gate =
    .accept = ✅ Принимаю
    .consent = ✅ Даю согласие

btn-devices =
    .item = { $platform_icon } { $device_name } — { $created_at }
    .rename = Переименовать
    .rename-icon = ✏️
    .delete = Удалить
    .delete-icon = 🗑
    .clear-name = Сбросить имя
    .clear-name-icon = ↩️
    .delete-all = Удалить все устройства
    .delete-all-icon = 🗑
    .reissue = Перевыпустить ссылку
    .reissue-icon = 🔄
    .confirm-delete = Да, удалить
    .confirm-delete-icon = ✅
    .confirm-reissue = Да, перевыпустить
    .confirm-reissue-icon = ✅
    .cancel-reissue = Отмена
    .cancel-reissue-icon = ❌

msg-subscriptions-list =
    <b>💳 Мои подписки</b>

    <blockquote>
    Выберите подписку, чтобы подключиться, продлить её или сменить план.
    </blockquote>
msg-subscriptions-connect =
    <b>🚀 Подключение</b>

    <blockquote>
    Выберите подписку, которую хотите подключить.
    </blockquote>
msg-subscription-card =
    { $is_trial ->
        [1] <b>🎁 Пробная подписка</b>
       *[0] <b>{ $has_plan_icon ->
            [1] { $plan_icon }
           *[0] 💳
        } Подписка: { $plan_label }</b>
    }
    <blockquote>
    • <b>Статус</b>: { $status ->
        [ACTIVE] 🟢 Активна
        [LIMITED] 🟡 Трафик исчерпан
        [EXPIRED] 🔴 Истекла
        [DISABLED] ⚫ Отключена
        [DELETED] Удалена
       *[other] { $status }
    }
    • <b>Лимит трафика</b>: { $traffic_limit ->
        [0] Безлимит
       *[other] { $traffic_limit } ГБ
    }
    • <b>Лимит устройств</b>: { $device_limit ->
        [0] Безлимит
       *[other] { $device_limit }
    }
    • <b>Действует до</b>: { $expire_at_local }
    { $grace }
    { $hold }
    </blockquote>

    { $auto_renew }
msg-referrals =
    <b>👥 Пригласить друзей</b>

    { $referral_link_note }
    <blockquote>
    • <b>Telegram</b>: <code>{ $referral_url }</code>
    • <b>Браузер</b>: <code>{ $cabinet_referral_url }</code>
    </blockquote>

    <b>📊 Статистика</b>:
    <blockquote>
    • <b>Приглашено вами</b>: { $referrals_level_1 }
    • <b>Приглашено вашими друзьями</b>: { $referrals_level_2 }
    • <b>Баллы</b>: { $points }
    • <b>Бонусные дни</b>: { $bonus_days }
    </blockquote>

frg-referral-link = Делитесь вашей уникальной ссылкой и получайте награды!
frg-referral-one-time-link = Делитесь вашей уникальной ссылкой и получайте награды! Ссылка одноразовая: приведёт одного друга и действует до { $expires_at }.

btn-subscriptions =
    .purchase = Купить подписку
    .purchase-icon = 💸
    .item = { $status ->
        [ACTIVE] 🟢 { $plan_name } · до { $expire_at }
        [UNLIMITED] 🟢 { $plan_name } · бессрочно
        [LIMITED] 🟡 { $plan_name } · трафик исчерпан
        [EXPIRED] 🔴 { $plan_name } · истекла { $expire_at }
        [DISABLED] ⚫ { $plan_name } · отключена
       *[other] { $plan_name } · { $expire_at }
    }

btn-subscription =
    .renew = Продлить
    .renew-icon = 🔄
    .change = Сменить план
    .change-icon = 🔃

msg-referrals-about =
    <b>❓ Как это работает?</b>

    <b>1️⃣ Поделитесь ссылкой</b>
    <blockquote>
    Отправьте её другу или покажите QR-код.
    </blockquote>

    <b>2️⃣ Друг регистрируется по ссылке</b>
    <blockquote>
    { $invitee_reward_amount ->
        [0] И закрепляется за вами.
       *[other] { $invitee_reward_trigger ->
            [FIRST_PURCHASE] И после первой покупки получает
           *[REGISTRATION] И сразу получает
        } +{ $invitee_reward_amount } { $invitee_reward_type ->
            [POINTS] { $invitee_reward_amount ->
                [one] балл
                [few] балла
               *[other] баллов
            }
           *[EXTRA_DAYS] { $invitee_reward_amount ->
                [one] бонусный день
                [few] бонусных дня
               *[other] бонусных дней
            }
        }.
    }
    </blockquote>

    <b>3️⃣ Друг оплачивает подписку</b>
    <blockquote>
    Вы получаете { $reward_terms }. { $accrual_strategy ->
        [EVERY_PAYMENT] За каждую его оплату: покупку, продление и смену тарифа.
       *[FIRST_PAYMENT] Только за его первую оплату.
    }
    { $reward_levels }
    </blockquote>

    { $reward_type ->
        [POINTS] <b>4️⃣ Обменивайте баллы</b>
        <blockquote>
        Нажмите «Вывести баллы» и напишите в поддержку — администратор проведёт обмен.
        </blockquote>
       *[EXTRA_DAYS] <b>4️⃣ Применяйте бонусные дни</b>
        <blockquote>
        Добавьте их к любой своей подписке.
        </blockquote>
    }

    <i>Пригласить можно только того, кто ещё не пользуется сервисом. Пробные подписки и подписки по промокоду наград не приносят. Если платёж вернут, награда за него аннулируется.</i>
frg-referral-terms = { $reward_strategy ->
        [PERCENT] { $reward_type ->
            [POINTS] { $amount }% от оплаты друга баллами
           *[EXTRA_DAYS] { $amount }% от купленных другом дней — бонусными днями
        }
       *[AMOUNT] { $reward_type ->
            [POINTS] +{ $amount } { $amount ->
                [one] балл
                [few] балла
               *[other] баллов
            } за оплату друга
           *[EXTRA_DAYS] +{ $amount } { $amount ->
                [one] день
                [few] дня
               *[other] дней
            } за оплату друга
        }
    }
frg-referral-levels = Друзья ваших друзей тоже приносят награду:
frg-referral-level = { $level } уровень — { $terms }
msg-referrals-redeem-amount =
    Бонусных дней: { $bonus_days }.

    Отправьте, сколько дней добавить к подписке (не больше { $max_days }), или обменяйте все.
msg-referrals-confirm-reset-code = Создать новую реферальную ссылку? Старая перестанет работать.
msg-referrals-redeem-target = Выберите подписку, к которой добавить { $bonus_days } { $bonus_days ->
        [one] бонусный день
        [few] бонусных дня
       *[other] бонусных дней
    }:

btn-referrals =
    .about = Как это работает?
    .about-icon = ❓
    .copy = Ссылка для Telegram
    .copy-icon = 📋
    .copy-cabinet = Ссылка для браузера
    .copy-cabinet-icon = 🌐
    .share = Поделиться ссылкой
    .share-icon = 📩
    .withdraw = Вывести баллы
    .withdraw-icon = 💎
    .redeem = Обменять бонусные дни
    .redeem-icon = 🎁
    .redeem-all = Все ({ $days })
    .redeem-all-icon = 🎁
    .qr = QR-код
    .qr-icon = 🧾
    .reset-code = Новая реферальная ссылка
    .reset-code-icon = 🔄
    .confirm-reset-code = Да, создать
    .confirm-reset-code-icon = ✅
    .cancel-reset-code = Отмена
    .cancel-reset-code-icon = ❌
    .add-link = Новая реферальная ссылка
    .add-link-icon = 🔄

btn-back =
    .general = Назад
    .general-icon = ⬅️

ntf-subscription =
    .gone = ❌ Эта подписка больше недоступна.

ntf-devices =
    .deleted = ✅ Устройство удалено.
    .all-deleted = ✅ Все устройства удалены.
    .reissued = ✅ Ссылка подключения перевыпущена.
    .failed = ❌ Что-то пошло не так. Попробуйте позже.
    .delete-cooldown = ⏳ Удалить устройство можно будет через { $wait }.
    .delete-all-cooldown = ⏳ Удалить все устройства можно будет через { $wait }.
    .reissue-cooldown = ⏳ Перевыпустить ссылку подключения можно будет через { $wait }.
    .renamed = ✅ Имя устройства сохранено.
    .name-cleared = ✅ Имя устройства сброшено.
    .name-too-long = ⚠️ Имя должно быть не длиннее { $max } символов.
    .gone = ❌ Это устройство уже отключено.

ntf-access =
    .restricted = 🚧 Технические работы. Попробуйте позже.
    .registration-disabled = ❌ Сервис недоступен для новых пользователей.
    .invite-only = ❌ Сервис доступен только по приглашениям.
    .payments-disabled = 🚧 Оплата временно недоступна! Вы получите уведомление после восстановления.

ntf-common =
    .unknown-error = ❌ Что-то пошло не так. Попробуйте ещё раз.
    .trial-unavailable = ⚠️ Пробный период недоступен.
    .trial-activated = ✅ Пробная подписка активирована.
    .connect-not-available = ⚠️ { $status ->
        [LIMITED] Вы израсходовали весь доступный объём трафика. { $is_trial ->
            [1] { $reset_in ->
                [none] Оформите подписку, чтобы продолжить пользоваться сервисом!
               *[other] Трафик будет восстановлен через { $reset_in }. Вы также можете оформить подписку, чтобы пользоваться сервисом без ограничений.
            }
           *[0] { $reset_in ->
                [none] Продлите подписку, чтобы сбросить трафик и продолжить пользоваться сервисом!
               *[other] Трафик будет восстановлен через { $reset_in }. Вы также можете продлить подписку, чтобы сбросить трафик.
            }
        }
        [EXPIRED] { $is_trial ->
            [1] Бесплатный пробный период завершён. Оформите подписку, чтобы продолжить пользоваться сервисом.
           *[0] Срок действия вашей подписки истёк. Продлите подписку или оформите новую.
        }
       *[other] Произошла ошибка при проверке статуса или подписка была отключена. Обратитесь в поддержку.
    }
    .access-restricted = ❌ Доступ ограничен.

ntf-purchase =
    .stars-rejected = Этот заказ уже нельзя оплатить. Начните покупку заново.
    .plan-unavailable = ❌ Этот тариф больше недоступен — выберите другой.
    .renew-unavailable = ⚠️ Этот тариф больше нельзя продлить — выберите другой.
    .limit-reached = ❌ Достигнут лимит подписок.
    .method-unavailable = ❌ Этот способ оплаты сейчас недоступен.
    .discount-used = ⚠️ Скидка уже использована — проверьте новую цену.
    .price-changed = ⚠️ Цена изменилась — выберите срок ещё раз, чтобы увидеть новую сумму.
    .failed = ❌ Не удалось создать платёж. Попробуйте позже.
    .no-plans = ❌ Нет доступных тарифов.
    .no-methods = ❌ Нет доступных способов оплаты.
    .invalid-email = ❌ Это не похоже на адрес почты. Проверьте и отправьте ещё раз.
    .charge-sent = ⏳ Платёж обрабатывается. Результат придёт отдельным сообщением.
    .card-declined = ❌ Банк отклонил оплату. Выберите другой способ оплаты.
    .charge-in-progress = ⏳ Предыдущая оплата ещё обрабатывается. Платить повторно не нужно.

msg-purchase-plan = <b>💳 Выберите тариф</b>
msg-purchase-duration =
    <b>⏳ Выберите длительность</b>

    { $plan_details }

    { $discount_notice }

    { $plan_changed_notice }
msg-purchase-email =
    <b>📧 Укажите email</b>

    Отправьте адрес почты сообщением — на него придёт чек об оплате.
msg-purchase-method =
    <b>💳 Выберите способ оплаты</b>

    { $plan_details }

    { $discount_notice }
frg-purchase-plan =
    <b>{ $plan_name }</b>:
    <blockquote>
    { $description }
    • <b>Лимит трафика</b>: { $traffic_limit ->
        [0] Безлимит
       *[other] { $traffic_limit } ГБ
    }
    • <b>Лимит устройств</b>: { $device_limit ->
        [0] Безлимит
       *[other] { $device_limit }
    }
    • <b>Длительность</b>: { $period }
    </blockquote>
frg-purchase-discount = <i>Цены указаны с учётом вашей скидки { $percent }%</i>
frg-purchase-plan-changed = <i>ℹ️ Условия тарифа изменились с момента покупки. После продления подписка перейдёт на новые условия — они указаны выше.</i>
msg-purchase-confirm =
    <b>🛒 { $purchase_type ->
        [RENEW] Подтверждение продления
        [CHANGE] Подтверждение смены тарифа
       *[other] Подтверждение покупки
    }</b>

    <blockquote>
    • <b>Тариф</b>: { $plan_name } · { $period }
    • <b>Лимит трафика</b>: { $traffic_limit ->
        [0] Безлимит
       *[other] { $traffic_limit } ГБ
    }
    • <b>Лимит устройств</b>: { $device_limit ->
        [0] Безлимит
       *[other] { $device_limit }
    }
    • <b>Способ оплаты</b>: { $method }
    </blockquote>

    <blockquote>
    • <b>Цена тарифа</b>: { $base_price }
    • <b>Зачёт оплаты прежнего тарифа</b>: −{ $credit }
    • <b>Акция тарифа</b>: { $promo_percent }%
    • <b>Ваша скидка</b>: { $discount_percent }%
    • <b>Минимальный платёж</b>: { $min_amount }
    • <b>Итого</b>: { $is_free ->
        [1] Бесплатно
       *[0] { $has_saving ->
            [1] <s>{ $total_before }</s> <b>{ $total }</b>
           *[0] <b>{ $total }</b>
        }
    }
    <i>Вы экономите { $savings }</i>
    </blockquote>

    { $plan_changed_notice }

    { $recurring_notice }

    { $type_notice }

    { $terms_notice }
frg-purchase-change-unlimited-notice = { $kind ->
        [credit] <i>⚠️ Текущая подписка будет <u>заменена</u> выбранным тарифом. Оплаченное за текущую бессрочную подписку уже вычтено из цены.</i>
       *[other] <i>⚠️ Текущая подписка будет <u>заменена</u> выбранным тарифом. Неиспользованная часть оплаты <u>не переносится</u>.</i>
    }
frg-purchase-change-credit-days-notice = <i>⚠️ Текущая подписка будет <u>заменена</u> выбранным тарифом. За неиспользованную часть оплаты к новому сроку добавится <b>{ $days }</b>.</i>
frg-purchase-terms-notice = <i>Оплачивая, вы принимаете { $documents ->
        [offer] <a href="https://t.me/{ $bot_username }?start={ $offer_payload }">Публичную оферту</a>
        [recurring] <a href="https://t.me/{ $bot_username }?start={ $recurring_payload }">условия автоплатежей</a>
       *[both] <a href="https://t.me/{ $bot_username }?start={ $offer_payload }">Публичную оферту</a> и <a href="https://t.me/{ $bot_username }?start={ $recurring_payload }">условия автоплатежей</a>
    }</i>
frg-subscription-recurring = <b>Автопродление включено</b>
frg-subscription-recurring-off = <b>Автопродление отключено</b>
frg-subscription-recurring-paused = <b>Автопродление приостановлено</b>
btn-recurring =
    .consent-off = Включить автопродление
    .consent-off-icon = ⬜
    .consent-on = Автопродление включено
    .consent-on-icon = ✅
    .terms = Условия автоплатежей
    .terms-icon = 📄
    .enable = Автопродление: выключено
    .enable-icon = ⬜
    .disable = Автопродление: включено
    .disable-icon = ✅
    .keep = Оставить автопродление
    .keep-icon = ✅
    .disable-anyway = Всё равно выключить
    .disable-anyway-icon = ❌
ntf-recurring =
    .consent-required = Для оплаты через ЮKassa подтвердите согласие на автопродление или выберите другой способ оплаты.
    .terms-changed = Условия оплаты или автопродления изменились. Выберите срок и подтвердите согласие заново.
    .payment-in-progress = Автоматическое продление этой подписки уже оплачивается. Дождитесь результата — повторно платить не нужно.
    .enabled = Автопродление включено.
    .disabled = Автопродление отключено. Новых списаний не будет; уже отправленный платёж может завершиться.
    .unavailable = Автопродление недоступно. Оплатите подписку через ЮKassa или обратитесь в поддержку.
msg-purchase-pay = Заказ создан. Нажмите кнопку ниже, чтобы оплатить.
msg-purchase-link-choice = У вас уже есть подписка { $plan_name }. Продлить её или купить ещё одну?
msg-purchase-new-choice = У вас уже есть оплаченная подписка. Вы уверены, что хотите купить ещё одну, а не продлить действующую?
msg-purchase-renew-choice = У вас уже есть оплаченная подписка { $plan_name }. Продлить её или купить ещё одну?

btn-purchase =
    .duration = { $period } — { $is_free ->
        [1] Бесплатно
       *[0] { $price } { $currency_symbol }
    }
    .back-plans = Назад к выбору тарифа
    .back-plans-icon = ⬅️
    .back-duration = Изменить длительность
    .back-duration-icon = ⬅️
    .back-method = Изменить способ оплаты
    .back-method-icon = ⬅️
    .method = { $gateway } — { $price } { $currency_symbol }{ $min_amount ->
        [1] {" "}(минимальный платёж)
       *[other] { $markup ->
            [0] {""}
           *[other] {" "}(+{ $markup }%)
        }
    }
    .pay = Оплатить { $amount }
    .pay-icon = 💳
    .get-free = Получить бесплатно
    .get-free-icon = 🎁
    .go-to-payment = Перейти к оплате
    .go-to-payment-icon = 💳
    .menu = Главное меню
    .menu-icon = ↩️
    .link-renew = Продлить: { $subscription }
    .link-renew-icon = 🔄
    .link-new = Купить новую
    .link-new-icon = 💸
    .confirm-new = Да, купить новую
    .confirm-new-icon = ✅
    .cancel-new = Отмена
    .cancel-new-icon = ❌
    .renew-instead = Продлить
    .renew-instead-icon = 🔄
    .buy-another = Купить ещё одну
    .buy-another-icon = 💸

saved-method =
    .unlink-card = карту •• { $last4 }
    .unlink-method = способ оплаты «{ $name }»
    .card = Сохранённая карта •• { $last4 }
    .unnumbered = { $name } (сохранено)
btn-saved-method =
    .item = { $card }
    .remove = Отвязать
    .remove-icon = 🗑
ntf-saved-method =
    .removed = ✅ Карта отвязана.
    .gone = ⚠️ Эта карта уже отвязана.
    .charging = ⏳ Оплата этой картой ещё обрабатывается. Отвязать карту можно после её результата.
msg-saved-methods =
    <b>💳 Сохранённые способы оплаты</b>

    { $count ->
        [0] Сохранённых карт нет.
       *[other] Этими картами оплачиваются покупки и автопродление. Выберите карту, чтобы отвязать её.
    }
msg-saved-method-remove =
    <b>Отвязать { $card }?</b>

    Автопродление выключится у подписок: { $subscriptions }. Сами подписки останутся до конца срока.

msg-payment-result-success =
    <b>✅ Оплата прошла успешно!</b>

    { $purchase_type ->
    [RENEW] Подписка { $plan_name } продлена.
    [CHANGE] Тариф изменён на { $plan_name }.
    *[NEW] Подписка { $plan_name } активирована. Чтобы начать пользоваться сервисом, нажмите «Подключиться» и следуйте инструкциям!
    }
msg-payment-result-failed =
    <b>❌ Произошла ошибка!</b>

    Не волнуйтесь, техподдержка уже уведомлена и свяжется с вами в ближайшее время. Приносим извинения за неудобства.
msg-payment-result-canceled = <b>Оплата отменена.</b> Заказ больше не действует — можно оформить его заново.

btn-payment-result =
    .subscription = Моя подписка
    .subscription-icon = 💳
    .retry = Попробовать снова
    .retry-icon = 🔄
    .menu = Главное меню
    .menu-icon = ↩️

gateway-method-name =
    .SBP = СБП
    .BANK_CARD = Карта
    .SBERPAY = SberPay
    .TPAY = T-Pay
    .ALFA_PAY = Alfa Pay
    .YOO_MONEY = ЮMoney
    .ALL = Все способы

gateway-name =
    .TELEGRAM_STARS = Telegram Stars
    .YOOKASSA = YooKassa
    .YOOMONEY = YooMoney
    .VALUTIX = Valutix
    .CRYPTOMUS = Cryptomus
    .HELEKET = Heleket
    .CRYPTOPAY = CryptoPay
    .FREEKASSA = FreeKassa
    .MULENPAY = MulenPay
    .PAYMASTER = PayMaster
    .PLATEGA = Platega
    .ROBOKASSA = RoboKassa
    .URLPAY = UrlPay
    .WATA = Wata
    .ROLLYPAY = RollyPay
    .ANTILOPAY = Antilopay
    .PAYPALYCH = Paypalych
    .RIOPAY = RioPay
    .AURAPAY = AuraPay
    .SEVERPAY = SeverPay
    .LAVA = Lava
    .CLOUDPAYMENTS = CloudPayments
    .PAYPEAR = PayPear
    .CISPAY = cisPay
    .PAY_2328 = 2328.io
    .RECRYPTO = ReCrypto

ntf-referrals =
    .disabled = ❌ Реферальная программа сейчас не работает.
    .no-subscription = ❌ У вас нет подписки, к которой можно добавить бонусные дни.
    .days-redeemed = ✅ Бонусные дни успешно добавлены к вашей подписке.
    .redeem-failed = ❌ Бонусные дни нельзя добавить к этой подписке.
    .invalid-days = ❌ Отправьте целое число дней от 1 до { $max_days }.
    .code-reset = ✅ Ваша реферальная ссылка обновлена. Старая больше не будет работать.
    .reset-cooldown = ⏳ Обновить реферальную ссылку можно будет через { $wait }.
    .link-added = ✅ Ваша реферальная ссылка обновлена.
    .link-limit = ❌ Больше активных ссылок создать нельзя. Создать новую можно будет, когда одну из текущих используют или она истечёт.
    .link-invalid = ⚠️ Ссылка-приглашение недействительна: её уже использовали или срок действия истёк.

ntf-promocode =
    .not-found = ❌ Промокод не найден.
    .expired = ❌ Срок действия промокода истёк.
    .already-activated = ❌ Вы уже активировали этот промокод.
    .discount-not-better = ⚠️ Промокод не применён: ваша текущая скидка такая же или больше.
    .not-available = ❌ Этот промокод вам недоступен.
    .no-target-subscription = ❌ У вас нет активной подписки, к которой можно применить этот промокод.
    .link-no-target = 🎁 Промокод { $code } добавляет дни, трафик или устройства к подписке, но подходящей подписки у вас пока нет. Введите его позже в разделе «Промокод».
    .activated = ✅ Промокод активирован!
    .activation-failed = ❌ Не удалось активировать промокод. Попробуйте позже.
    .too-many-attempts = ⏳ Слишком много попыток. Попробуйте через минуту.

msg-promocode-input =
    <b>🎟 Промокод</b>

    Отправьте промокод сообщением.
msg-promocode-target =
    <b>🎟 Промокод</b>

    Выберите подписку, к которой применить промокод.
msg-promocode-confirm =
    <b>🎟 Промокод <code>{ $promo_code }</code></b>

    🎁 Вы получите: { $promo_reward_type ->
        [DURATION] <b>+{ $promo_reward } { $promo_reward ->
            [one] день
            [few] дня
           *[other] дней
        }</b> к сроку подписки.
        [TRAFFIC] <b>+{ $promo_reward } ГБ</b> к лимиту трафика.
        [DEVICES] <b>+{ $promo_reward } { $promo_reward ->
            [one] устройство
            [few] устройства
           *[other] устройств
        }</b> к лимиту устройств.
        [SUBSCRIPTION] подписку <b>{ $promo_plan_name }</b> { $promo_reward ->
            [0] <b>навсегда</b>
           *[other] на <b>{ $promo_reward } { $promo_reward ->
                [one] день
                [few] дня
               *[other] дней
            }</b>
        }.
        [PERSONAL_DISCOUNT] постоянную <b>скидку { $promo_reward }%</b> на все покупки.
        [PURCHASE_DISCOUNT] <b>скидку { $promo_reward }%</b> на следующую покупку.
       *[other] награду на ваш аккаунт.
    }

    { $promo_reward_type ->
        [TRAFFIC] ⚠️ <i>Бонус сохранится при продлении, но сгорит при смене тарифа.</i>
        [DEVICES] ⚠️ <i>Бонус сохранится при продлении, но сгорит при смене тарифа.</i>
       *[other] { "" }
    }

    Нажмите «Применить» для активации.
msg-promocode-confirm-will-replace = ⚠️ <i>Промокод заменит вашу текущую подписку.</i>

btn-promocode =
    .confirm = Применить
    .confirm-icon = ✅
    .cancel = Отмена
    .cancel-icon = ❌

platform-icon =
    .ios = 📱
    .android = 🤖
    .windows = 🖥
    .macos = 💻
    .linux = 🐧
    .default = ❓

btn-broadcast =
    .unsubscribe = Отписаться от рассылки
    .resubscribe = Снова получать акции
    .resubscribe-icon = 🔔

ntf-broadcast =
    .unsubscribed = Вы больше не будете получать акции. Сервисные сообщения продолжат приходить.
    .resubscribed = ✅ Вы снова будете получать акции.
    .promo-gone = ❌ Это предложение больше недоступно.
    .start-required = Нажмите /start, чтобы продолжить.

ntf-requirements =
    .channel = Чтобы продолжить, подпишитесь на наш канал.
    .channel-not-found = ⚠️ Пока не видим подписку. Подпишитесь и попробуйте ещё раз.
    .trial-paused = Вы отписались от канала, поэтому пробный период приостановлен. Подпишитесь снова, чтобы продолжить.
    .trial-resumed = Вы снова подписаны на канал — пробный период возобновлён.
    .trial-revoked = Вы отписались от канала, поэтому пробный период отозван. Повторная подписка на канал его не восстановит.

btn-requirements =
    .subscribe = Подписаться
    .subscribe-icon = ❤️
    .check = Я подписался
    .check-icon = ✅

ntf-cabinet-login =
    .link = Нажмите кнопку, чтобы войти в веб-кабинет. Ссылка одноразовая и действует 5 минут.
    .expired = ⚠️ Ссылка для входа устарела. Запросите новую в кабинете.
    .unavailable = ⚠️ Вход в кабинет через Telegram сейчас недоступен. Попробуйте позже или войдите другим способом.
    .confirm-title = 🔐 Запрос на вход
    .confirm = Кто-то хочет войти в ваш личный кабинет через Telegram. Если это вы — нажмите «Войти».
    .device = Устройство
    .ip = IP-адрес
    .confirm-footer = Если вход запрашивали не вы, нажмите «Отмена».
    .confirmed-title = ✅ Вход подтверждён
    .confirmed = Вернитесь в браузер, чтобы продолжить.
    .declined = ❌ Вход отменён

btn-cabinet-login =
    .open = Войти в кабинет
    .open-icon = 🌐
    .confirm = Войти
    .confirm-icon = ✅
    .decline = Отмена
    .decline-icon = ❌

ntf-cabinet-link =
    .link = Нажмите кнопку, чтобы привязать этот Telegram к аккаунту в веб-кабинете. Ссылка одноразовая и действует 5 минут.
    .confirm-title = 🔗 Запрос на привязку
    .confirm = Кто-то хочет привязать этот Telegram к аккаунту в личном кабинете. Если это вы — нажмите «Привязать».
    .confirm-staff = Кто-то хочет привязать этот Telegram к аккаунту в панели управления. Если это вы — нажмите «Привязать».
    .staff-taken = ⚠️ Этот Telegram уже привязан к другому аккаунту магазина, поэтому к панели управления его привязать нельзя. Подробности — в панели управления.
    .confirm-merge = Кто-то хочет привязать этот Telegram к аккаунту в личном кабинете, ваш профиль в боте объединится с ним. Если это вы — нажмите «Привязать».
    .account = Аккаунт
    .confirm-footer = Если привязку запрашивали не вы, нажмите «Отмена».
    .confirmed-title = ✅ Привязка подтверждена
    .confirmed = Вернитесь в браузер — привязка завершится там.
    .declined = ❌ Привязка отменена
    .expired = ⚠️ Ссылка для привязки устарела. Запросите новую в кабинете.

btn-cabinet-link =
    .open = Привязать к кабинету
    .open-icon = 🔗
    .confirm = Привязать
    .confirm-icon = ✅
    .decline = Отмена
    .decline-icon = ❌

time-unit =
    .day = { $value ->
        [one] { $value } день
        [few] { $value } дня
       *[other] { $value } дней
    }
    .month = { $value ->
        [one] { $value } месяц
        [few] { $value } месяца
       *[other] { $value } месяцев
    }
    .year = { $value ->
        [one] { $value } год
        [few] { $value } года
       *[other] { $value } лет
    }
    .hour = { $value } ч
    .minute = { $value } мин
    .unlimited = Навсегда
    .no-expiry = бессрочно

inline-invite =
    .title = Пригласить друга
    .description = Нажмите, чтобы отправить пригласительную ссылку!
    .message =
        🚀 Привет! Хочешь стабильный и быстрый VPN?

        { $bot_name } — поможет тебе с этим!

        ↘️ ЖМИ КНОПКУ И ПОПРОБУЙ БЕСПЛАТНО!

btn-inline-invite =
    .start = Присоединиться
    .start-icon = 🚀

frg-purchase-recurring-required = Этот способ оплаты работает только с автопродлением: включите его, чтобы оплатить.

frg-subscription-recurring-retrying = <b>Автоплатёж не прошёл</b>
frg-subscription-recurring-keep =
    <b>Выключить автопродление?</b>
    Пока автопродление включено, подписка продлевается сама — не нужно следить за сроком, а перед списанием придёт уведомление с суммой.
    Без него доступ отключится { $expire_at }, если не продлить подписку вручную.
frg-subscription-recurring-pending = <b>Автоплатёж обрабатывается</b>. Ждём подтверждения от банка. Выключение автопродления не отменит этот платёж, только следующие.
frg-subscription-recurring-in-flight = <b>Автоплатёж обрабатывается</b>. Ждём подтверждения от банка. Выключение автопродления не отменит этот платёж, только следующие.
frg-subscription-recurring-reason = Причина: { $reason }.
frg-subscription-recurring-next-retry = Мы попробуем снова { $when }. Можно не ждать и продлить подписку вручную.
frg-subscription-recurring-next-payment = Следующее списание: { $when }.
frg-subscription-recurring-next-check = Следующая проверка платежа: { $when }.

msg-trial-captcha =
    Подтвердите, что вы не робот. Нажмите на эмодзи с картинки — он самый большой.
    Осталось попыток: { $attempts }.
msg-trial-captcha-cooldown = Слишком много неверных ответов. Попробуйте получить пробный период через час.
msg-trial-captcha-unavailable = Проверка временно недоступна. Попробуйте позже.
ntf-trial-captcha =
    .wrong = Неверно. Вот новая картинка.
    .stale = Эта картинка устарела. Выберите эмодзи на новой.
    .cooldown = Неверно. Попробуйте через час.
    .passed = Проверка пройдена. Подтвердите заказ ещё раз.
    .unavailable = Проверка временно недоступна. Попробуйте позже.
