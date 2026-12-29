// This file is loaded with a plain <script> at the beginning of the <head>. It is not part of a
// bundle, because bundles are deferred and this has to run before any other script of the page.
// It must not import anything.
(function () {
    "use strict";

    const configEl = document.currentScript;
    if (!configEl || window.myndarisCookieConsent) {
        return;
    }
    const config = JSON.parse(configEl.dataset.config);
    // Same order as OPTIONAL_CATEGORIES in tools.py.
    const CATEGORIES = ["preferences", "statistics", "marketing"];
    const COOKIE_RE = /^(\d{1,9})\.([01]{3})\.(\d{10})\.([0-9a-f]{32})$/;
    const DAY = 86400;
    // As Odoo does in the server.
    const CAMPAIGN_DAYS = 31;

    let choice = null;
    // Categories that some element of this page has already used.
    const used = new Set();
    // Elements created by other scripts that wait for consent.
    const heldEls = new Set();
    // Resolved when a script created by another one has to wait for consent (see page_readiness_patch.js).
    let resolveScriptHeld;
    const scriptHeld = new Promise((resolve) => (resolveScriptHeld = resolve));

    //--------------------------------------------------------------------------
    // Choice of the visitor
    //--------------------------------------------------------------------------

    function getCookie(name) {
        const prefix = `${name}=`;
        const found = document.cookie.split("; ").find((part) => part.startsWith(prefix));
        return found ? found.slice(prefix.length) : "";
    }

    function readChoice() {
        const match = COOKIE_RE.exec(getCookie(config.cookie));
        const age = match ? Date.now() / 1000 - Number(match[3]) : 0;
        if (!match || Number(match[1]) !== config.version || age < -DAY || age >= config.days * DAY) {
            return null;
        }
        return {
            categories: CATEGORIES.filter(
                (category, i) => match[2][i] === "1" && config.categories.includes(category)
            ),
            date: Number(match[3]),
            id: match[4],
        };
    }

    function isAllowed(category) {
        return !category || category === "necessary" || !!choice?.categories.includes(category);
    }

    function newId() {
        const bytes = window.crypto.getRandomValues(new Uint8Array(16));
        return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    }

    //--------------------------------------------------------------------------
    // Google Consent Mode v2
    //--------------------------------------------------------------------------

    function getGoogleConsent() {
        const state = (category) => (isAllowed(category) ? "granted" : "denied");
        return {
            ad_storage: state("marketing"),
            ad_user_data: state("marketing"),
            ad_personalization: state("marketing"),
            analytics_storage: state("statistics"),
            functionality_storage: state("preferences"),
            personalization_storage: state("preferences"),
        };
    }

    function updateGoogleConsent() {
        window.gtag("consent", "update", getGoogleConsent());
        window.gtag("set", "ads_data_redaction", !isAllowed("marketing"));
    }

    function startGoogleConsent() {
        // None of this contacts Google: the commands wait in a list until its script is loaded.
        window.dataLayer = window.dataLayer || [];
        window.gtag =
            window.gtag ||
            function gtag() {
                window.dataLayer.push(arguments);
            };
        window.gtag("consent", "default", {
            ad_storage: "denied",
            ad_user_data: "denied",
            ad_personalization: "denied",
            analytics_storage: "denied",
            functionality_storage: "denied",
            personalization_storage: "denied",
            security_storage: "granted",
        });
        updateGoogleConsent();
        if (config.analytics) {
            window.gtag("js", new Date());
            window.gtag("config", config.analytics);
        }
    }

    //--------------------------------------------------------------------------
    // Address rules. Keep them equal to `find_rule` in tools.py.
    //--------------------------------------------------------------------------

    function hostMatches(host, ruleHost) {
        if (ruleHost.endsWith(".*")) {
            const name = ruleHost.slice(0, -1);
            const position = host.startsWith(name) ? 0 : host.indexOf(`.${name}`) + 1;
            if (!position && !host.startsWith(name)) {
                return false;
            }
            return /^[a-z]{2,3}(\.[a-z]{2})?$/.test(host.slice(position + name.length));
        }
        return host === ruleHost || host.endsWith(`.${ruleHost}`);
    }

    function pathMatches(path, query, rule) {
        const [rulePath, ...rest] = rule.split("?");
        if (rulePath && path !== rulePath && !path.startsWith(`${rulePath}/`)) {
            return false;
        }
        const values = query.split("&");
        return rest
            .join("?")
            .split("&")
            .every((start) => values.some((value) => value.startsWith(start)));
    }

    function getCategory(url) {
        let parts;
        try {
            parts = new URL(url, window.location.href);
        } catch {
            return null;
        }
        if (parts.protocol !== "https:" && parts.protocol !== "http:") {
            return null;
        }
        const host = parts.hostname;
        const path = parts.pathname.toLowerCase();
        const query = parts.search.slice(1).toLowerCase();
        for (const [ruleHost, rulePath, category] of config.rules) {
            if (hostMatches(host, ruleHost) && pathMatches(path, query, rulePath)) {
                return category;
            }
        }
        return null;
    }

    /**
     * Category written in the element by the owner of the website. It goes before
     * the one of the address, as in `classify` in tools.py.
     *
     * @returns {string} empty if there is none
     */
    function getExplicitCategory(el) {
        const category = (el.dataset.cookieCategory || "").trim().toLowerCase();
        return category === "necessary" || CATEGORIES.includes(category) ? category : "";
    }

    function getElementCategory(el, url) {
        // Scripts empty the frames in this way, for example Odoo when a pop-up is closed.
        const isEmpty = !url.trim() || /^\s*about:/i.test(url);
        return (!isEmpty && getExplicitCategory(el)) || getCategory(url);
    }

    //--------------------------------------------------------------------------
    // Blocking
    //--------------------------------------------------------------------------

    const nativeSetAttribute = Element.prototype.setAttribute;
    const nativeSrc = new Map(
        [HTMLScriptElement, HTMLIFrameElement].map((type) => [
            type,
            Object.getOwnPropertyDescriptor(type.prototype, "src"),
        ])
    );

    function setNativeSrc(el, url) {
        if (el instanceof HTMLImageElement) {
            el.src = url;
        } else {
            const type = el instanceof HTMLScriptElement ? HTMLScriptElement : HTMLIFrameElement;
            nativeSrc.get(type).set.call(el, url);
        }
    }

    function notifyHeld(el) {
        if (el instanceof HTMLIFrameElement && el.isConnected) {
            document.dispatchEvent(new CustomEvent("myndaris_cookie_consent_held", { detail: { el } }));
        }
    }

    function notifyReleased(el) {
        el.dispatchEvent(new CustomEvent("myndaris_cookie_consent_released", { bubbles: true }));
    }

    /**
     * Keeps the address of an element for later if it needs a consent that has
     * not been given.
     *
     * @returns {boolean} whether the element has been blocked
     */
    function hold(el, url) {
        if (el.dataset.mccReleased) {
            return false;
        }
        const category = getElementCategory(el, url);
        if (isAllowed(category)) {
            if (category) {
                used.add(category);
            }
            if (el.dataset.mccCategory) {
                forget(el);
                // Another script has changed the address: the notice is not needed any more.
                notifyReleased(el);
            }
            return false;
        }
        el.dataset.mccSrc = url;
        el.dataset.mccCategory = category;
        heldEls.add(el);
        if (el instanceof HTMLIFrameElement) {
            setNativeSrc(el, "about:blank");
        } else if (el instanceof HTMLScriptElement) {
            resolveScriptHeld();
        }
        notifyHeld(el);
        return true;
    }

    function forget(el) {
        heldEls.delete(el);
        delete el.dataset.mccSrc;
        delete el.dataset.mccCategory;
    }

    /**
     * Scripts of other services usually load more scripts and frames: they are
     * checked at the moment they receive their address.
     */
    function watchAddresses() {
        for (const [type, descriptor] of nativeSrc) {
            Object.defineProperty(type.prototype, "src", {
                configurable: true,
                enumerable: true,
                get() {
                    return this.dataset.mccSrc || descriptor.get.call(this);
                },
                set(value) {
                    if (!hold(this, String(value))) {
                        descriptor.set.call(this, value);
                    }
                },
            });
            type.prototype.setAttribute = function (name, value) {
                if (String(name).toLowerCase() !== "src" || !hold(this, String(value))) {
                    nativeSetAttribute.call(this, name, value);
                }
            };
        }
    }

    function checkAddedElement(el) {
        if (el.dataset.mccCategory) {
            // Blocked by the server or by `hold`.
            if (el instanceof HTMLScriptElement && !heldEls.has(el)) {
                return;
            }
            // The script that creates an element can write its category after its address.
            el.dataset.mccCategory = getExplicitCategory(el) || el.dataset.mccCategory;
            if (isAllowed(el.dataset.mccCategory)) {
                release(el);
            } else {
                notifyHeld(el);
            }
            return;
        }
        const url = el.getAttribute("src");
        if (!url || el instanceof HTMLImageElement) {
            return;
        }
        if (el instanceof HTMLIFrameElement) {
            hold(el, url);
        } else if (document.readyState === "loading" && !isAllowed(getElementCategory(el, url))) {
            // Script written in the page: the browser has not run it yet.
            if (el.type) {
                el.dataset.mccType = el.type;
            }
            el.type = "text/plain";
            el.dataset.mccSrc = url;
            el.dataset.mccCategory = getElementCategory(el, url);
            el.removeAttribute("src");
        }
    }

    function watchPage() {
        const selector = "script, iframe, img[data-mcc-category]";
        new MutationObserver((records) => {
            for (const record of records) {
                for (const node of record.addedNodes) {
                    if (node.nodeType !== Node.ELEMENT_NODE) {
                        continue;
                    }
                    if (node.matches(selector)) {
                        checkAddedElement(node);
                    }
                    if (node.firstElementChild) {
                        node.querySelectorAll(selector).forEach(checkAddedElement);
                    }
                }
            }
        }).observe(document.documentElement, { childList: true, subtree: true });
    }

    //--------------------------------------------------------------------------
    // Release
    //--------------------------------------------------------------------------

    /**
     * Loads a frame, an image or a script created by another script.
     */
    function release(el) {
        const { mccSrc: url, mccCategory: category } = el.dataset;
        if (isAllowed(category)) {
            used.add(category);
        }
        forget(el);
        if (url) {
            setNativeSrc(el, url);
        }
        notifyReleased(el);
    }

    /**
     * Runs a script written in the page. The browser only runs new elements.
     *
     * @returns {Promise} resolved when the next script can run
     */
    function runScript(oldEl) {
        const { mccSrc: url, mccCategory: category, mccType: type } = oldEl.dataset;
        used.add(category);
        const scriptEl = document.createElement("script");
        for (const { name, value } of oldEl.attributes) {
            if (name !== "type" && !name.startsWith("data-mcc-")) {
                scriptEl.setAttribute(name, value);
            }
        }
        if (type) {
            scriptEl.type = type;
        }
        if (!url) {
            scriptEl.textContent = oldEl.textContent;
            oldEl.replaceWith(scriptEl);
            return Promise.resolve();
        }
        const isAsync = oldEl.hasAttribute("async");
        scriptEl.async = isAsync;
        return new Promise((resolve) => {
            if (isAsync) {
                resolve();
            } else {
                scriptEl.addEventListener("load", resolve);
                scriptEl.addEventListener("error", resolve);
            }
            setNativeSrc(scriptEl, url);
            oldEl.replaceWith(scriptEl);
        });
    }

    let isRunning = false;

    async function runScripts() {
        if (isRunning || document.readyState === "loading") {
            return;
        }
        isRunning = true;
        const selector = 'script[type="text/plain"][data-mcc-category]';
        const next = () =>
            [...document.querySelectorAll(selector)].find((el) => isAllowed(el.dataset.mccCategory));
        // In the order of the page: the scripts after an external one often need it.
        for (let el = next(); el; el = next()) {
            await runScript(el);
        }
        isRunning = false;
    }

    function releaseAllowed() {
        const frameEls = document.querySelectorAll("iframe[data-mcc-category], img[data-mcc-category]");
        for (const el of new Set([...heldEls, ...frameEls])) {
            if (isAllowed(el.dataset.mccCategory)) {
                release(el);
            }
        }
        runScripts();
    }

    //--------------------------------------------------------------------------
    // Changes of the choice
    //--------------------------------------------------------------------------

    function deleteCookies(categories) {
        const patterns = categories.flatMap((category) => config.serviceCookies[category] || []);
        const matches = (name) =>
            patterns.some((pattern) =>
                pattern.endsWith("*") ? name.startsWith(pattern.slice(0, -1)) : name === pattern
            );
        const labels = window.location.hostname.split(".");
        const domains = labels.map((_label, i) => labels.slice(i).join("."));
        for (const part of document.cookie.split("; ")) {
            const name = part.split("=")[0];
            if (!name || !matches(name)) {
                continue;
            }
            const expired = `${name}=; path=/; max-age=0`;
            document.cookie = expired;
            for (const domain of domains) {
                document.cookie = `${expired}; domain=${domain}`;
            }
        }
    }

    /**
     * Saves the campaign that is in the address of the page. The server could not
     * do it when the page was opened, because there was no consent yet, and the
     * cookies bar of Odoo, which does this when it is accepted, is not in the page.
     */
    function saveCampaign() {
        const params = new URLSearchParams(window.location.search);
        for (const [param, cookieName] of Object.entries(config.campaignCookies)) {
            // These characters cannot be in a cookie.
            const value = (params.get(param) || "").replace(/[;\x00-\x1f\x7f]+/g, " ").trim();
            if (!value) {
                continue;
            }
            document.cookie = `${cookieName}=${value}; path=/; max-age=${CAMPAIGN_DAYS * DAY}`;
            if (["utm_source", "utm_medium", "utm_campaign"].includes(param)) {
                // Read by the blocks of Odoo that are only shown to the visitors of a campaign.
                const name = param.replace("utm_", "data-utm-");
                nativeSetAttribute.call(document.documentElement, name, value.replace(/(^["']|["']$)/g, ""));
            }
        }
    }

    function applyChoice(newChoice) {
        const hadMarketing = isAllowed("marketing");
        const withdrawn = (choice?.categories || []).filter(
            (category) => !newChoice?.categories.includes(category)
        );
        choice = newChoice;
        updateGoogleConsent();
        if (!hadMarketing && isAllowed("marketing")) {
            saveCampaign();
        }
        if (withdrawn.length) {
            deleteCookies(withdrawn);
            if (withdrawn.some((category) => used.has(category))) {
                // The scripts that are already running can only be stopped by loading the page again.
                window.location.reload();
                return;
            }
        }
        releaseAllowed();
        const detail = { categories: choice ? [...choice.categories] : [] };
        document.dispatchEvent(new CustomEvent("myndaris_cookie_consent", { detail }));
        if (choice) {
            // Events of the cookies bar of Odoo, for the modules that listen to them.
            const hasAll = CATEGORIES.every(isAllowed);
            document.dispatchEvent(new Event(hasAll ? "optionalCookiesAccepted" : "optionalCookiesDenied"));
        }
    }

    function save(categories, action) {
        const accepted = config.categories.filter((category) => categories.includes(category));
        const newChoice = {
            categories: accepted,
            date: Math.floor(Date.now() / 1000),
            id: choice?.id || newId(),
        };
        const flags = CATEGORIES.map((category) => (accepted.includes(category) ? "1" : "0")).join("");
        document.cookie = [
            `${config.cookie}=${config.version}.${flags}.${newChoice.date}.${newChoice.id}`,
            "path=/",
            `max-age=${config.days * DAY}`,
            "samesite=lax",
            ...(window.location.protocol === "https:" ? ["secure"] : []),
        ].join("; ");
        // The server repeats the cookie, because Safari deletes after 7 days the ones saved by scripts,
        // and records the choice if that is enabled. The choice is valid even if this fails.
        fetch(config.url, {
            method: "POST",
            keepalive: true,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: {
                    action,
                    categories: accepted,
                    consent_id: newChoice.id,
                    version: config.version,
                },
            }),
        }).catch(() => {});
        applyChoice(newChoice);
    }

    /**
     * Applies a choice made in another tab.
     */
    function refresh() {
        const newChoice = readChoice();
        if (newChoice && newChoice.date !== choice?.date) {
            applyChoice(newChoice);
        }
    }

    //--------------------------------------------------------------------------
    // Start
    //--------------------------------------------------------------------------

    choice = readChoice();
    window.myndarisCookieConsent = {
        /** @returns {{categories: string[], date: number, id: string}|null} null if there is no answer */
        getChoice: () => choice && { ...choice, categories: [...choice.categories] },
        /** @param {string} category necessary, preferences, statistics or marketing */
        hasConsent: isAllowed,
        scriptHeld,
        save,
        /** Loads a single frame, without changing the choice of the visitor. */
        releaseFrame(el) {
            el.dataset.mccReleased = "1";
            release(el);
        },
    };
    startGoogleConsent();
    if (config.block) {
        watchAddresses();
        watchPage();
        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", releaseAllowed);
        } else {
            releaseAllowed();
        }
    }
    document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
            refresh();
        }
    });
})();
