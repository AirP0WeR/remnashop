"""Starting texts the dashboard offers for an empty document, never shown to customers.

Values in braces are for the shop owner to fill in before saving.
"""

from typing import Final

from app.core.enums import LegalDocumentKind, Locale
from app.modules.legal.dto import LegalTemplateDto

_OFFER_RU: Final[str] = """\
Настоящий документ — публичная оферта {Исполнитель} (далее — Исполнитель) любому лицу (далее — \
Клиент) заключить договор на оказание услуг сервиса {Название сервиса} на условиях ниже. Оплата \
услуги означает полное и безоговорочное принятие оферты.

## 1. Предмет

1.1. Исполнитель предоставляет Клиенту доступ к VPN-сервису на срок и по тарифу, выбранным при \
оплате.
1.2. Тариф определяет срок действия подписки, лимит трафика и количество устройств.

## 2. Стоимость и оплата

2.1. Стоимость указана в боте и личном кабинете на момент оплаты.
2.2. Оплата принимается через платёжные системы, доступные при оформлении.
2.3. Пробный период, промокоды, реферальные бонусы и скидки предоставляются по правилам, \
действующим на момент их применения. Исполнитель может изменить эти правила; изменения не \
затрагивают уже оплаченные услуги.

## 3. Продление и смена тарифа

3.1. Продление прибавляет оплаченный срок к текущему.
3.2. При смене тарифа неиспользованный остаток подписки засчитывается в новый тариф; \
приобретённые дополнения при этом не переносятся.

## 4. Возврат средств

4.1. Клиент вправе отказаться от услуги в любое время, написав на {контакты}. Возвращается \
стоимость неиспользованного периода за вычетом фактически понесённых Исполнителем расходов.
4.2. Возврат производится тем же способом, которым была произведена оплата. После возврата доступ \
к подписке прекращается.

## 5. Ответственность

5.1. Исполнитель не гарантирует доступность конкретных сайтов и сервисов и не отвечает за \
ограничения, введённые третьими лицами, провайдерами или государственными органами.
5.2. Исполнитель не отвечает за перебои, вызванные причинами вне его инфраструктуры, кроме \
случаев, предусмотренных законом.
5.3. Клиент самостоятельно отвечает за соблюдение законодательства при использовании сервиса.

## 6. Реквизиты Исполнителя

{ФИО или наименование}
ИНН: {ИНН}
ОГРН или ОГРНИП: {ОГРН}
Адрес: {адрес}
Режим работы: {режим работы}
Контакты: {контакты}
"""

_OFFER_EN: Final[str] = """\
This document is a public offer from {Provider} (the "Provider") to any person (the "Customer") \
to enter into an agreement for the services of {Service name} on the terms below. Paying for the \
service means full and unconditional acceptance of this offer.

## 1. Subject

1.1. The Provider gives the Customer access to a VPN service for the period and plan chosen at \
payment.
1.2. The plan sets the subscription period, the traffic limit and the number of devices.

## 2. Price and payment

2.1. The price is shown in the bot and the web cabinet at the time of payment.
2.2. Payment is accepted through the payment systems offered at checkout.
2.3. Trials, promo codes, referral bonuses and discounts follow the rules in force when they are \
applied. The Provider may change these rules; changes do not affect services already paid for.

## 3. Renewal and plan changes

3.1. A renewal adds the paid period to the current one.
3.2. On a plan change the unused remainder is credited to the new plan; purchased add-ons are not \
carried over.

## 4. Refunds

4.1. The Customer may withdraw from the service at any time by writing to {contacts}. The price \
of the unused period is refunded, less the expenses the Provider has actually incurred.
4.2. Refunds are made by the same method as the payment. Access to the subscription ends after a \
refund.

## 5. Liability

5.1. The Provider does not guarantee access to any particular website or service and is not \
liable for restrictions imposed by third parties, network operators or authorities.
5.2. The Provider is not liable for outages caused outside its infrastructure, except as the law \
provides.
5.3. The Customer is responsible for complying with the law when using the service.

## 6. Provider details

{Full name or company name}
Tax ID: {tax ID}
Registration number: {registration number}
Address: {address}
Business hours: {business hours}
Contacts: {contacts}
"""

_USER_AGREEMENT_RU: Final[str] = """\
Соглашение регулирует использование бота и личного кабинета сервиса {Название сервиса}. Начиная \
работу с ботом или входя в кабинет, вы принимаете это соглашение.

## 1. Аккаунт

1.1. Вход возможен через Telegram, внешние сервисы авторизации или код на электронную почту.
1.2. Вы отвечаете за сохранность доступа к аккаунтам, через которые входите.
1.3. По вашему запросу администрация может объединить несколько ваших аккаунтов в один.

## 2. Запрещается

- использовать сервис для незаконной деятельности;
- рассылать спам, проводить атаки на сети и распространять вредоносное ПО;
- передавать или перепродавать ключ подписки третьим лицам сверх лимита устройств;
- обходить технические ограничения сервиса;
- злоупотреблять реферальной программой, промокодами и пробным периодом.

## 3. Нарушения

При нарушении соглашения администрация вправе заблокировать аккаунт и прекратить действие \
подписки. Стоимость неиспользованного периода возвращается за вычетом фактически понесённых \
расходов.

## 4. Уведомления

Сервисные сообщения о подписке и платежах приходят всегда. Рекламные рассылки — только с вашего \
согласия; отписаться можно в любой момент по ссылке в письме.

## 5. Изменения

Соглашение может меняться. При существенных изменениях вас попросят принять новую редакцию.

## 6. Споры

Споры решаются по законодательству {юрисдикция}, если закон о защите прав потребителей не \
предусматривает иного. Претензию можно направить на {контакты}.
"""

_USER_AGREEMENT_EN: Final[str] = """\
This agreement governs the use of the bot and the web cabinet of {Service name}. By starting to \
use the bot or signing in to the cabinet, you accept it.

## 1. Account

1.1. You can sign in with Telegram, an external sign-in provider or a code sent to your email.
1.2. You are responsible for keeping access to the accounts you sign in with.
1.3. On your request the administration can merge several of your accounts into one.

## 2. You must not

- use the service for illegal activity;
- send spam, attack networks or distribute malware;
- share or resell the subscription key beyond the device limit;
- circumvent the technical limits of the service;
- abuse the referral program, promo codes or the trial.

## 3. Violations

If you break this agreement, the administration may block the account and end the subscription. \
The price of the unused period is refunded, less the expenses actually incurred.

## 4. Notifications

Service messages about your subscription and payments are always sent. Marketing messages are \
sent only with your consent; unsubscribe any time with the link in the email.

## 5. Changes

This agreement may change. For significant changes you will be asked to accept the new version.

## 6. Disputes

Disputes are governed by the law of {jurisdiction}, unless consumer protection law provides \
otherwise. You can send a claim to {contacts}.
"""

_PRIVACY_POLICY_RU: Final[str] = """\
Политика описывает, какие данные сервис {Название сервиса} обрабатывает и зачем. Оператор данных \
— {Исполнитель}, ИНН {ИНН}, адрес: {адрес}.

## 1. Какие данные мы собираем

- Telegram ID, имя, имя пользователя и язык интерфейса;
- адрес электронной почты, если вы его указали;
- данные входа через внешние сервисы авторизации;
- IP-адрес, сведения о браузере и устройстве, время последней активности;
- источник перехода в сервис: ссылку, рекламные метки;
- идентификаторы и названия устройств, подключённых к подписке;
- историю покупок и операций, реферальные связи, идентификатор сохранённого способа оплаты.

## 2. Чего мы не собираем

Мы не храним содержимое трафика и список посещаемых сайтов. Данные банковских карт обрабатывает \
платёжная система, а не мы.

## 3. Зачем

- выдавать и продлевать доступ к сервису;
- принимать оплату и делать возвраты;
- отвечать на обращения в поддержку;
- защищать сервис от злоупотреблений;
- отправлять сервисные уведомления и, с вашего согласия, рекламные рассылки.

Основания обработки: договор с вами (п. 5 ч. 1 ст. 6 Федерального закона № 152-ФЗ) и ваше \
согласие — для целей, которые выходят за рамки договора.

## 4. Кому мы передаём данные

Платёжным системам, почтовому сервису, хостинг-провайдеру и Telegram — только в объёме, нужном \
для работы сервиса: {перечень получателей и стран}. Другим лицам — только по требованию закона.

## 5. Сроки хранения

Данные хранятся, пока существует аккаунт. Технические журналы хранятся {срок}. При \
удалении аккаунта данные обезличиваются, кроме тех, которые закон обязывает хранить, например \
сведений об оплатах.

## 6. Ваши права

Вы можете узнать, какие данные о вас хранятся, исправить или удалить их и отозвать согласие на \
обработку. Для этого напишите на {контакты}.
"""

_PRIVACY_POLICY_EN: Final[str] = """\
This policy explains what data {Service name} processes and why. The data controller is \
{Provider}, tax ID {tax ID}, address: {address}.

## 1. What we collect

- Telegram ID, name, username and interface language;
- your email address, if you provided one;
- sign-in data from external sign-in providers;
- IP address, browser and device details, time of last activity;
- how you came to the service: the link and its advertising tags;
- identifiers and names of the devices connected to the subscription;
- purchase and transaction history, referral links between accounts, the identifier of a saved \
payment method.

## 2. What we do not collect

We do not store the contents of your traffic or the websites you visit. Card details are \
processed by the payment system, not by us.

## 3. Why

- to give and renew access to the service;
- to accept payments and make refunds;
- to answer support requests;
- to protect the service from abuse;
- to send service notifications and, with your consent, marketing messages.

Legal grounds: our agreement with you and your consent for purposes beyond that agreement.

## 4. Who we share data with

Payment systems, the email service, the hosting provider and Telegram, only as far as the service \
needs: {list of recipients and countries}. Anyone else only when the law requires it.

## 5. Retention

Data is kept while the account exists. Technical logs are kept for {period}. When an \
account is deleted, its data is anonymized, except what the law requires us to keep, such as \
payment records.

## 6. Your rights

You can find out what data we hold about you, correct or delete it and withdraw your consent to \
its processing. Write to {contacts}.
"""

_PERSONAL_DATA_CONSENT_RU: Final[str] = """\
Нажимая кнопку «Даю согласие» под этим документом, я свободно, своей волей и в своём интересе даю \
{Исполнитель}, ИНН {ИНН}, адрес: {адрес} (далее — Оператор) согласие на обработку моих \
персональных данных в сервисе {Название сервиса}.

## 1. Цели обработки

- регистрация и вход в бот и личный кабинет;
- выдача, продление и обслуживание подписки;
- приём оплаты и возвраты;
- ответы на обращения в поддержку;
- защита сервиса от злоупотреблений;
- отправка сервисных уведомлений.

## 2. Какие данные обрабатываются

- Telegram ID, имя, имя пользователя и язык интерфейса;
- адрес электронной почты, если он указан;
- данные входа через внешние сервисы авторизации;
- IP-адрес, сведения о браузере и устройстве, время последней активности;
- источник перехода в сервис: ссылка, рекламные метки;
- идентификаторы и названия устройств, подключённых к подписке;
- история покупок и операций, реферальные связи, идентификатор сохранённого способа оплаты.

## 3. Действия с данными

Сбор, запись, систематизация, накопление, хранение, уточнение, извлечение, использование, передача \
лицам из раздела 4, блокирование, удаление и уничтожение — с использованием средств автоматизации.

## 4. Кому передаются данные

Платёжным системам, почтовому сервису, хостинг-провайдеру и Telegram — только в объёме, нужном для \
целей из раздела 1: {перечень получателей и стран}.

## 5. Срок и отзыв

Согласие действует, пока существует аккаунт, или до отзыва. Отозвать его можно, написав на \
{контакты}. После отзыва Оператор прекращает обработку и удаляет данные, кроме тех, которые обязан \
хранить по закону; пользоваться сервисом без согласия нельзя.
"""

_PERSONAL_DATA_CONSENT_EN: Final[str] = """\
By pressing “I give my consent” under this document, I freely and of my own will give \
{Provider}, tax ID {tax ID}, address: {address} (the "Controller") my consent to the processing of \
my personal data in {Service name}.

## 1. Purposes

- signing up and signing in to the bot and the web cabinet;
- giving, renewing and servicing the subscription;
- accepting payments and making refunds;
- answering support requests;
- protecting the service from abuse;
- sending service notifications.

## 2. Data processed

- Telegram ID, name, username and interface language;
- email address, if provided;
- sign-in data from external sign-in providers;
- IP address, browser and device details, time of last activity;
- how I came to the service: the link and its advertising tags;
- identifiers and names of the devices connected to the subscription;
- purchase and transaction history, referral links between accounts, the identifier of a saved \
payment method.

## 3. What is done with the data

Collection, recording, organization, storage, updating, retrieval, use, transfer to the parties in \
section 4, blocking, deletion and destruction, by automated means.

## 4. Who receives the data

Payment systems, the email service, the hosting provider and Telegram, only as far as the purposes \
in section 1 need: {list of recipients and countries}.

## 5. Term and withdrawal

This consent is valid while the account exists or until withdrawn. To withdraw it, write to \
{contacts}. After that the Controller stops processing and deletes the data, except what the law \
requires it to keep; the service can't be used without this consent.
"""

_RECURRING_TERMS_RU: Final[str] = """\
## Порядок списаний

Списания выполняются автоматически сохранённым способом оплаты через ЮKassa, без отдельного \
подтверждения каждого платежа, в сроки и в пределах суммы, указанных выше. Разовая скидка на \
продления не распространяется. Если стоимость превысит предел или изменятся условия тарифа, \
автосписания остановятся. Уже отправленный платёж может завершиться позже.

## Отказ от автопродления

Отозвать согласие можно кнопкой «Отключить автопродление» в настройках подписки в боте или в \
личном кабинете. Отказ прекращает новые попытки списания, оплаченный срок сохраняется. Сохранённый \
способ оплаты удаляется в срок, указанный выше. Повторное подключение требует нового согласия.
"""

_RECURRING_TERMS_EN: Final[str] = """\
## How charges work

Charges are made automatically with the payment method saved with YooKassa, without confirming \
each one, at the times and up to the amount stated above. One-time discounts do not apply to \
renewals. If the price exceeds the limit or the plan's terms change, automatic charges stop. A \
payment already submitted may complete later.

## Withdrawing consent

Withdraw consent with “Disable auto-renewal” in your subscription settings in the bot or the web \
account. Withdrawal stops new charge attempts; the paid period is kept. The saved payment method \
is deleted within the period stated above. Reconnecting requires fresh consent.
"""

LEGAL_TEMPLATES: Final[tuple[LegalTemplateDto, ...]] = (
    LegalTemplateDto(
        kind=LegalDocumentKind.OFFER, locale=Locale.RU, title="Публичная оферта", body=_OFFER_RU
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.OFFER, locale=Locale.EN, title="Public offer", body=_OFFER_EN
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.USER_AGREEMENT,
        locale=Locale.RU,
        title="Пользовательское соглашение",
        body=_USER_AGREEMENT_RU,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.USER_AGREEMENT,
        locale=Locale.EN,
        title="User agreement",
        body=_USER_AGREEMENT_EN,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.PRIVACY_POLICY,
        locale=Locale.RU,
        title="Политика конфиденциальности",
        body=_PRIVACY_POLICY_RU,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.PRIVACY_POLICY,
        locale=Locale.EN,
        title="Privacy policy",
        body=_PRIVACY_POLICY_EN,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.PERSONAL_DATA_CONSENT,
        locale=Locale.RU,
        title="Согласие на обработку персональных данных",
        body=_PERSONAL_DATA_CONSENT_RU,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.PERSONAL_DATA_CONSENT,
        locale=Locale.EN,
        title="Personal data processing consent",
        body=_PERSONAL_DATA_CONSENT_EN,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.RECURRING_TERMS,
        locale=Locale.RU,
        title="Условия автоплатежей",
        body=_RECURRING_TERMS_RU,
    ),
    LegalTemplateDto(
        kind=LegalDocumentKind.RECURRING_TERMS,
        locale=Locale.EN,
        title="Auto-renewal terms",
        body=_RECURRING_TERMS_EN,
    ),
)
