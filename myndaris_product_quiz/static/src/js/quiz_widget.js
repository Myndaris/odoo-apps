/** @odoo-module **/

const CREDIT_SELECTOR = ".o_myndaris_quiz_credit";
// Time to see which answer has been chosen before going on.
const NEXT_DELAY = 220;
// Room for a header fixed at the top, as in the property `scroll-margin-top` of the styles.
const HEADER_HEIGHT = 100;

/**
 * A product quiz: shows one question at a time and asks the server for the products. The answers are
 * only kept in the history entry of the page, so that the result is still there when the visitor comes
 * back from a product.
 */
export class QuizWidget {
    /**
     * @param {HTMLElement} el the element with the class `o_myndaris_quiz`
     * @param {Object} options
     * @param {Function} options.addToCart adds `{ productTemplateId, productId }` to the cart
     * @param {boolean} [options.isEditing] whether the page is open in the website editor
     */
    constructor(el, { addToCart, isEditing = false }) {
        this.el = el;
        this.addToCart = addToCart;
        this.isEditing = isEditing;
        this.quizId = parseInt(el.dataset.quizId) || 0;
        this.contentEl = el.querySelector(".o_myndaris_quiz_content");
        // In its own page the server has already written the quiz.
        this.isReady = Boolean(el.dataset.isReady);
        // The questions answered, the last one at the end.
        this.path = [];
        // Changes with each request of a result, and when the visitor stops waiting for it.
        this.requestId = 0;
        this.onClick = this.onClick.bind(this);
    }

    /** Ask for the quiz without showing it yet. */
    async load() {
        if (this.isReady) {
            return;
        }
        this.html = "";
        if (this.quizId || this.isEditing) {
            try {
                this.html = (await this.call("content")).html;
            } catch {
                // Without the quiz the block is hidden.
            }
        }
    }

    /** Show the quiz and follow what the visitor does. */
    start() {
        if (!this.contentEl) {
            return;
        }
        if (!this.isReady) {
            // Rendered and escaped by the server.
            this.contentEl.innerHTML = this.html;
            this.el.classList.toggle("o_myndaris_quiz_empty", !this.html);
        }
        this.removeRepeatedCredits();
        if (this.isEditing) {
            return;
        }
        this.el.addEventListener("click", this.onClick);
        const answerIds = window.history.state?.myndarisQuiz?.[this.quizId];
        if (answerIds && this.getScreen("result")) {
            this.showResult(answerIds, { isNew: false });
        }
    }

    destroy() {
        this.isDestroyed = true;
        clearTimeout(this.timer);
        this.el.removeEventListener("click", this.onClick);
        if (!this.isReady) {
            // The quiz must not be saved in the page by the editor.
            this.contentEl?.replaceChildren();
            this.el.classList.remove("o_myndaris_quiz_empty");
        }
    }

    async call(route, params = {}) {
        const response = await fetch(`/myndaris_quiz/${route}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                jsonrpc: "2.0",
                method: "call",
                params: { quiz_id: this.quizId, ...params },
            }),
        });
        const { result, error } = await response.json();
        if (error || result === undefined) {
            throw new Error(error?.data?.message || "The quiz did not answer");
        }
        return result;
    }

    //--------------------------------------------------------------------------
    // Screens
    //--------------------------------------------------------------------------

    getScreen(name) {
        return this.contentEl.querySelector(`[data-screen="${name}"]`);
    }

    showScreen(name) {
        for (const screenEl of this.contentEl.querySelectorAll("[data-screen]")) {
            screenEl.hidden = screenEl.dataset.screen !== name;
        }
    }

    /** The credit is shown once, even if the page has several quizzes. */
    removeRepeatedCredits() {
        const [, ...repeatedEls] = document.querySelectorAll(CREDIT_SELECTOR);
        for (const creditEl of repeatedEls) {
            creditEl.remove();
        }
    }

    /** Move the keyboard and the screen reader to the new content, and scroll if it is out of sight. */
    focusOn(headingEl) {
        headingEl.focus({ preventScroll: true });
        const { top } = this.contentEl.getBoundingClientRect();
        if (top < HEADER_HEIGHT || headingEl.getBoundingClientRect().bottom > window.innerHeight * 0.7) {
            this.contentEl.scrollIntoView({ block: "start" });
        }
    }

    //--------------------------------------------------------------------------
    // Questions
    //--------------------------------------------------------------------------

    get questionEl() {
        return this.path.at(-1);
    }

    getChosen(questionEl) {
        return [...questionEl.querySelectorAll(".o_myndaris_quiz_answer[aria-pressed=true]")];
    }

    begin() {
        this.path = [];
        this.requestId++;
        for (const answerEl of this.contentEl.querySelectorAll(".o_myndaris_quiz_answer")) {
            answerEl.setAttribute("aria-pressed", "false");
        }
        for (const buttonEl of this.contentEl.querySelectorAll("[data-quiz-action=continue]")) {
            buttonEl.disabled = true;
        }
        this.setResult(null);
        this.path.push(this.contentEl.querySelector(".o_myndaris_quiz_question"));
        this.showScreen("questions");
        this.showQuestion();
        // Only for the anonymous totals: the visitor does not wait for it.
        this.call("start").catch(() => {});
    }

    showQuestion() {
        const screenEl = this.getScreen("questions");
        for (const questionEl of screenEl.querySelectorAll(".o_myndaris_quiz_question")) {
            questionEl.hidden = questionEl !== this.questionEl;
        }
        screenEl.querySelector(".o_myndaris_quiz_loading").hidden = true;
        screenEl.querySelector(".o_myndaris_quiz_error").hidden = true;
        const current = this.path.length;
        const total = current - 1 + parseInt(this.questionEl.dataset.remaining);
        const countEl = screenEl.querySelector(".o_myndaris_quiz_count");
        countEl.textContent = countEl.dataset.text
            .replace("{current}", current)
            .replace("{total}", total);
        this.setProgress((current - 1) / total);
        this.focusOn(this.questionEl.querySelector(".o_myndaris_quiz_heading"));
    }

    setProgress(ratio) {
        const trackEl = this.contentEl.querySelector(".o_myndaris_quiz_track");
        const percentage = Math.round(ratio * 100);
        trackEl.setAttribute("aria-valuenow", percentage);
        trackEl.firstElementChild.style.width = `${percentage}%`;
    }

    choose(answerEl) {
        const { questionEl } = this;
        if (questionEl.dataset.multiple) {
            const isChosen = answerEl.getAttribute("aria-pressed") === "true";
            answerEl.setAttribute("aria-pressed", String(!isChosen));
            questionEl.querySelector("[data-quiz-action=continue]").disabled =
                !this.getChosen(questionEl).length;
            return;
        }
        for (const otherEl of this.getChosen(questionEl)) {
            otherEl.setAttribute("aria-pressed", "false");
        }
        answerEl.setAttribute("aria-pressed", "true");
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.next(), NEXT_DELAY);
    }

    next() {
        const jumpEl = this.getChosen(this.questionEl).find((answerEl) => answerEl.dataset.nextId);
        const nextId = (jumpEl || this.questionEl).dataset.nextId;
        if (nextId === "0") {
            this.finish();
            return;
        }
        this.path.push(this.contentEl.querySelector(`[data-question-id="${nextId}"]`));
        this.showQuestion();
    }

    back() {
        clearTimeout(this.timer);
        this.requestId++;
        // From the message of an error, back to the last question.
        if (!this.questionEl.hidden) {
            this.path.pop();
        }
        if (this.path.length) {
            this.showQuestion();
        } else {
            this.showScreen("start");
            this.contentEl.querySelector("[data-quiz-action=start]").focus();
        }
    }

    //--------------------------------------------------------------------------
    // Result
    //--------------------------------------------------------------------------

    finish() {
        const answerIds = this.path
            .flatMap((questionEl) => this.getChosen(questionEl))
            .map((answerEl) => parseInt(answerEl.dataset.answerId));
        return this.showResult(answerIds, { isNew: true });
    }

    async showResult(answerIds, { isNew }) {
        const screenEl = this.getScreen("questions");
        const loadingEl = screenEl.querySelector(".o_myndaris_quiz_loading");
        const errorEl = screenEl.querySelector(".o_myndaris_quiz_error");
        if (isNew) {
            this.questionEl.hidden = true;
            errorEl.hidden = true;
            loadingEl.hidden = false;
            this.setProgress(1);
        }
        const requestId = ++this.requestId;
        let result;
        try {
            result = await this.call("finish", { answer_ids: answerIds, is_new: isNew });
        } catch {
            result = false;
        }
        // The visitor may have gone back, or started again, while the result was on its way.
        if (this.isDestroyed || requestId !== this.requestId) {
            return;
        }
        loadingEl.hidden = true;
        if (!result?.html) {
            errorEl.hidden = !isNew;
            this.setResult(null);
            return;
        }
        const resultEl = this.getScreen("result");
        // Rendered and escaped by the server.
        resultEl.innerHTML = result.html;
        this.showScreen("result");
        this.setResult(answerIds);
        if (isNew) {
            this.focusOn(resultEl.querySelector(".o_myndaris_quiz_heading"));
        }
    }

    /** Remember the answers in this entry of the history of the browser, or forget them. */
    setResult(answerIds) {
        const { state } = window.history;
        if (answerIds || state?.myndarisQuiz?.[this.quizId]) {
            const quizzes = { ...state?.myndarisQuiz, [this.quizId]: answerIds };
            window.history.replaceState({ ...state, myndarisQuiz: quizzes }, "");
        }
    }

    async share() {
        const resultEl = this.contentEl.querySelector(".o_myndaris_quiz_result");
        const url = new URL(resultEl.dataset.url, window.location.origin).href;
        const isPhone = window.matchMedia("(pointer: coarse)").matches;
        if (isPhone && navigator.share) {
            // Closing the menu of the phone is not an error.
            await navigator.share({ title: document.title, url }).catch(() => {});
            return;
        }
        try {
            await navigator.clipboard.writeText(url);
            resultEl.querySelector(".o_myndaris_quiz_shared").hidden = false;
        } catch {
            const linkEl = resultEl.querySelector(".o_myndaris_quiz_link");
            linkEl.value = url;
            linkEl.hidden = false;
            linkEl.select();
        }
    }

    async buy(buttonEl) {
        buttonEl.disabled = true;
        try {
            await this.addToCart({
                productTemplateId: parseInt(buttonEl.dataset.productTemplateId),
                productId: parseInt(buttonEl.dataset.productId),
            });
        } finally {
            buttonEl.disabled = false;
        }
    }

    //--------------------------------------------------------------------------
    // Handlers
    //--------------------------------------------------------------------------

    onClick(ev) {
        const answerEl = ev.target.closest(".o_myndaris_quiz_answer");
        if (answerEl) {
            this.choose(answerEl);
            return;
        }
        const buttonEl = ev.target.closest("[data-quiz-action]");
        switch (buttonEl?.dataset.quizAction) {
            case "start":
            case "restart":
                this.begin();
                break;
            case "back":
                this.back();
                break;
            case "continue":
                this.next();
                break;
            case "retry":
                this.finish();
                break;
            case "share":
                this.share();
                break;
            case "cart":
                this.buy(buttonEl);
                break;
        }
    }
}
