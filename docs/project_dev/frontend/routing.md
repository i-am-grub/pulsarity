# Routing and Dynamic Pages

The Pulsarity frontend uses `vue-router` under `frontend/src/router/` to serve
static public/admin views, enforce authentication and password-reset guards,
and mount server-registered plugin pages at runtime.

## Module layout

-   `index.ts`: Creates the `router` instance (with `createWebHistory()` and
    `scrollBehavior`), wires `createDynamicRouteManager()` and
    `createRouterGuards()`, and re-exports `router`, `setupRouter`,
    `initializeRouter`, `loadDynamicRoutes`, `clearDynamicRoutes`, and
    `registeredRoutes`.
-   `routes.ts`: Augments `vue-router`'s `RouteMeta` (`title`, `titleKey`,
    `requiresAuth`, `isDynamic`) and defines the static `routes` table
    (`/` public views, `/reset-password`, `/admin` views, and fallback
    redirects).
-   `dynamicRoutes.ts`: Manages server-registered `UIPage` routes fetched from
    `GET /api/ui-pages`, exposing `loadDynamicRoutes()`,
    `clearDynamicRoutes()`, and the reactive `registeredRoutes` `ComputedRef`.
-   `guards.ts`: Implements `initializeRouter()`, `resolveRouteTitle()`,
    `beforeEach` / `afterEach` navigation hooks, and auth-driven dynamic route
    synchronization.

## Startup and deep-link resolution

```mermaid
sequenceDiagram
    participant Main as main.ts
    participant Router as router/guards.ts
    participant Auth as stores/auth.ts
    participant Dyn as router/dynamicRoutes.ts

    Main->>Router: setupRouter() (after app.use(pinia))
    Main->>Router: app.use(router)
    Router->>Router: beforeEach(to)
    Router->>Auth: checkUserAuthenticated()
    alt Authenticated
        Router->>Dyn: loadDynamicRoutes()
    end
    opt Initial URL hit catch-all before dynamic routes loaded
        Router->>Router: re-resolve to.redirectedFrom.fullPath
    end
```

-   **Registration order in `main.ts`:** `setupRouter()` must be called *after*
    `app.use(pinia)` and *before* `app.use(router)` (mirroring
    `initWebsocketRouter()`), so navigation guards can read
    `useAuthenticationStore()` and run on the initial navigation.
-   **Shared bootstrap:** `App.vue` calls `initializeRouter()` inside
    `onMounted()` alongside other startup fetches rather than calling
    `checkUserAuthenticated()` and `loadDynamicRoutes()` separately. Concurrent
    callers share the same initialization promise.
-   **Catch-all re-resolution:** Because `routes.ts` ends with
    `/admin/:pathMatch(.*)*` and `/:pathMatch(.*)*` fallback redirects, a
    direct load or refresh on a dynamic route (such as `/admin/<plugin_page>`)
    initially matches a fallback. On the first navigation, `beforeEach` waits
    for `initializeRouter()` and, if `to.redirectedFrom` is set and the
    original path now resolves without redirecting, replaces the navigation with
    `to.redirectedFrom.fullPath`.

## Dynamic routes and admin navigation

-   **Replace-all semantics:** `loadDynamicRoutes()` aborts any in-flight
    `/api/ui-pages` request, removes all previously registered dynamic routes
    via stored `router.addRoute()` disposers, and registers the latest server
    list. Static routes are untouched.
-   **Parent and collision checks:** Dynamic pages require non-empty `name` and
    `parentName` fields, an existing parent route
    (`router.hasRoute(parentName)`), and no collision with an
    already-registered route name.
-   **BlankView + ElementTreeContainer:** Dynamic routes render
    `BlankView.vue` because `AdminView.vue` appends
    `<ElementTreeContainer :element-key="$route.name as string" />` below
    `<RouterView />`, allowing backend `UIElementTree` mappings keyed by
    `route.name` to populate the page.
-   **Reactive sidebar (`AdminView.vue`):** `AdminView.vue` derives parent and
    child navigation links in a `computed()` from `registeredRoutes` (not a
    one-time `router.getRoutes()` call during setup) and groups items by
    `path.split("/")` depth under `/admin`.

## Guards, titles, and auth sync

-   **Access control:** Routes with `meta.requiresAuth` (such as `/admin` and
    its children) redirect unauthenticated users to `home_overview` (`/`), and
    redirect authenticated users with `passwordResetRequired` to
    `password_reset` (`/reset-password`).
-   **Auth state changes:** `setupRouter()` watches
    `authStore.isAuthenticated` after initialization completes—reloading
    dynamic routes on login, and calling `clearDynamicRoutes()` on logout
    (redirecting to `home_overview` if the user is currently on a
    `requiresAuth` or `isDynamic` route).
-   **Document titles:** `afterEach` updates `document.title` from the deepest
    matched route's `meta.titleKey` (via `i18n.global.t` when present in the
    active localization pack) or falls back to `meta.title` and `"Pulsarity"`.
    `setupRouter()` also watches the active locale and its loaded messages so
    `document.title` refreshes when a localization pack finishes loading or the
    user switches languages.
