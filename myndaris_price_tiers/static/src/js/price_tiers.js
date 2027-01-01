import { formatFloat } from '@web/core/utils/numbers';

function getQuantityInput(container) {
    return container.closest('.js_product')?.querySelector('input[name="add_qty"]');
}

/**
 * Brings a price into view if the list is long, without moving the page.
 */
function showTier(tier) {
    const list = tier.closest('.o_myndaris_pt_scroll');
    const { scrollPaddingTop, scrollPaddingBottom } = getComputedStyle(list);
    const listRect = list.getBoundingClientRect();
    const tierRect = tier.getBoundingClientRect();
    const above = tierRect.top - listRect.top;
    const below = listRect.bottom - tierRect.bottom;
    if (above < parseFloat(scrollPaddingTop) || below < parseFloat(scrollPaddingBottom)) {
        list.scrollTop += above - (listRect.height - tierRect.height) / 2;
    }
}

/**
 * Fades the end of a long list while there are more prices below.
 */
function updateScrollHint(container) {
    const list = container.querySelector('.o_myndaris_pt_scroll');
    if (list) {
        const hidden = list.scrollHeight - list.clientHeight;
        list.classList.toggle('o_myndaris_pt_long', hidden > 1);
        list.classList.toggle('o_myndaris_pt_more', hidden - list.scrollTop > 1);
    }
}

/**
 * Highlights the price of the chosen quantity and tells how much is missing for the next one.
 *
 * @param {HTMLElement} container - The element with the quantity prices
 */
export function updatePriceTiers(container) {
    const input = getQuantityInput(container);
    if (!input) {
        return;
    }
    const quantity = parseInt(input.value) || 1;
    let nextTier;
    container.querySelectorAll('[data-pt-min]').forEach((tier, index) => {
        const min = parseInt(tier.dataset.ptMin);
        const max = parseInt(tier.dataset.ptMax) || Infinity;
        // The first price is also the one of the quantities below the minimum of the product.
        const isActive = quantity <= max && (quantity >= min || index === 0);
        const wasActive = tier.classList.contains('o_myndaris_pt_active');
        tier.classList.toggle('o_myndaris_pt_active', isActive);
        if (isActive) {
            tier.setAttribute('aria-current', 'true');
            if (!wasActive) {
                showTier(tier);
            }
        } else {
            tier.removeAttribute('aria-current');
        }
        if (index && !nextTier && min > quantity) {
            nextTier = tier;
        }
    });

    const messageEl = container.querySelector('.o_myndaris_pt_message');
    if (!messageEl) {
        return;
    }
    let message = '';
    // The maximum is the available stock: do not ask for units that cannot be bought.
    const maximum = parseFloat(input.dataset.max) || Infinity;
    if (nextTier && parseInt(nextTier.dataset.ptMin) <= maximum) {
        const missing = parseInt(nextTier.dataset.ptMin) - quantity;
        message = messageEl.dataset.ptText
            .replaceAll('{quantity}', () => formatFloat(missing, { digits: [0, 0] }))
            .replaceAll('{price}', () => nextTier.dataset.ptPrice);
    }
    // Screen readers announce the message when it is written, even if it is the same.
    if (messageEl.textContent !== message) {
        messageEl.textContent = message;
    }
}

/**
 * Shows the quantity prices of the chosen variant and unit.
 *
 * @param {HTMLElement} container
 * @param {string} html - Made by the server; empty if the price never goes down
 */
export function replacePriceTiers(container, html) {
    // Nothing is replaced while the prices are the same, to keep the focus and the scroll.
    if (container.myndarisPriceTiers !== html) {
        container.myndarisPriceTiers = html;
        container.innerHTML = html;
        updateScrollHint(container);
    }
    updatePriceTiers(container);
}

/**
 * Puts the minimum quantity of the clicked price in the quantity box.
 *
 * @param {HTMLElement} container
 * @param {HTMLElement} target - The clicked element
 */
export function choosePriceTier(container, target) {
    const input = getQuantityInput(container);
    const quantity = target.closest('.o_myndaris_pt_selectable [data-pt-min]')?.dataset.ptMin;
    if (input && quantity && input.value !== quantity) {
        input.value = quantity;
        input.dispatchEvent(new Event('change', { bubbles: true }));
    }
}

/**
 * Updates the list while the quantity changes and while the list moves.
 *
 * @param {HTMLElement} container
 * @returns {Function} stops the updates
 */
export function followQuantity(container) {
    const input = getQuantityInput(container);
    const update = () => updatePriceTiers(container);
    const updateHint = () => updateScrollHint(container);
    input?.addEventListener('input', update);
    input?.addEventListener('change', update);
    // The list is replaced when the variant changes: its scroll is only seen here with a capture.
    container.addEventListener('scroll', updateHint, true);
    window.addEventListener('resize', updateHint);
    updateHint();
    update();
    return () => {
        input?.removeEventListener('input', update);
        input?.removeEventListener('change', update);
        container.removeEventListener('scroll', updateHint, true);
        window.removeEventListener('resize', updateHint);
    };
}
