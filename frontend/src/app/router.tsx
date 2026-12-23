import { createBrowserRouter, Navigate } from "react-router-dom";

import { RequireAuth, RequireGuest } from "@shared/lib/route-guards";
import { DashboardLayout } from "@widgets/dashboard-layout/DashboardLayout";
import { AppRouteError, PageRouteError } from "@widgets/route-error/RouteError";

import {
  AdminsPage,
  AdvertisingPage,
  AnalyticsFunnelPage,
  AnalyticsLtvPage,
  AnalyticsPromocodesPage,
  AnalyticsSourcesPage,
  AnalyticsRetentionPage,
  AnalyticsRevenuePage,
  AnalyticsMetricsPage,
  AnalyticsTrialPage,
  AnalyticsPage,
  ApiTokensPage,
  AppearanceSettingsPage,
  BackupsPage,
  BlacklistPage,
  BotSettingsPage,
  BroadcastDetailsPage,
  BroadcastEditorPage,
  BroadcastsPage,
  CabinetSettingsPage,
  DashboardPage,
  EventLogPage,
  DebugKitPage,
  DebugVariantsPage,
  GatewaysSettingsPage,
  GeneralSettingsPage,
  LoginPage,
  NotFoundPage,
  OAuthCallbackPage,
  TransactionsLayout,
  TransactionsPage,
  RecurringPaymentsPage,
  PlansPage,
  PricingPage,
  ProfilePage,
  PromocodesPage,
  ReferralsListPage,
  RewardsSettingsPage,
  SettingsPage,
  SubscriptionsPage,
  TranslationsSettingsPage,
  SupportPage,
  UsersPage,
} from "./lazy-pages";

export const router = createBrowserRouter([
  {
    errorElement: <AppRouteError />,
    children: [
      {
        path: "/",
        element: (
          <RequireGuest>
            <LoginPage />
          </RequireGuest>
        ),
      },
      {
        path: "/oauth2/callback/:provider",
        element: <OAuthCallbackPage />,
      },
      {
        path: "/dashboard",
        element: (
          <RequireAuth>
            <DashboardLayout />
          </RequireAuth>
        ),
        children: [
          {
            errorElement: (
              <div data-fills-main data-under-header className="flex flex-1 flex-col md:pt-5">
                <PageRouteError />
              </div>
            ),
            children: [
              { index: true, element: <DashboardPage /> },
              {
                path: "settings",
                element: <SettingsPage />,
                children: [
                  { index: true, element: <GeneralSettingsPage /> },
                  { path: "bot", element: <BotSettingsPage /> },
                  { path: "cabinet", element: <CabinetSettingsPage /> },
                  { path: "translations", element: <TranslationsSettingsPage /> },
                  { path: "connect", element: <Navigate to="../cabinet" replace /> },
                  { path: "api-tokens", element: <ApiTokensPage /> },
                  { path: "appearance", element: <AppearanceSettingsPage /> },
                  { path: "gateways", element: <GatewaysSettingsPage /> },
                  { path: "backups", element: <BackupsPage /> },
                  { path: "blacklist", element: <BlacklistPage /> },
                  { path: "pricing", element: <PricingPage /> },
                  { path: "rewards", element: <RewardsSettingsPage /> },
                ],
              },
              { path: "profile", element: <ProfilePage /> },
              { path: "admins", element: <AdminsPage /> },
              { path: "support", element: <SupportPage /> },
              { path: "users", element: <UsersPage /> },
              { path: "subscriptions", element: <SubscriptionsPage /> },
              {
                path: "transactions",
                element: <TransactionsLayout />,
                children: [
                  { index: true, element: <TransactionsPage /> },
                  { path: "recurring", element: <RecurringPaymentsPage /> },
                ],
              },
              { path: "plans", element: <PlansPage /> },
              { path: "promocodes", element: <PromocodesPage /> },
              { path: "broadcasts", element: <BroadcastsPage /> },
              { path: "broadcasts/new", element: <BroadcastEditorPage /> },
              { path: "broadcasts/:id/edit", element: <BroadcastEditorPage /> },
              { path: "broadcasts/:id", element: <BroadcastDetailsPage /> },
              { path: "referrals", element: <ReferralsListPage /> },
              { path: "advertising", element: <AdvertisingPage /> },
              {
                path: "analytics",
                element: <AnalyticsPage />,
                children: [
                  { index: true, element: <AnalyticsMetricsPage /> },
                  { path: "revenue", element: <AnalyticsRevenuePage /> },
                  { path: "funnel", element: <AnalyticsFunnelPage /> },
                  { path: "trial", element: <AnalyticsTrialPage /> },
                  { path: "retention", element: <AnalyticsRetentionPage /> },
                  { path: "cohorts", element: <Navigate to="../retention" replace /> },
                  { path: "ltv", element: <AnalyticsLtvPage /> },
                  { path: "sources", element: <AnalyticsSourcesPage /> },
                  { path: "promocodes", element: <AnalyticsPromocodesPage /> },
                ],
              },
              { path: "events", element: <EventLogPage /> },
              { path: "debug", element: <DebugKitPage /> },
              { path: "debug/variants", element: <DebugVariantsPage /> },
            ],
          },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
