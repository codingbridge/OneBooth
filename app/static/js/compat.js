/**
 * Fills in what Safari on iOS 12 lacks, so an old iPad can run the console.
 * Load it before the page's own script. Newer browsers skip every part.
 * New syntax such as a?.b can't be filled in: it stops the whole script on iOS 12.
 */
(function () {
    if (!Element.prototype.replaceChildren) {
        Element.prototype.replaceChildren = function (...nodes) {
            while (this.firstChild) this.removeChild(this.firstChild);
            this.append(...nodes);
        };
    }

    // The style sheet greys out and blocks [inert] elements.
    if (!("inert" in HTMLElement.prototype)) {
        Object.defineProperty(HTMLElement.prototype, "inert", {
            configurable: true,
            get() { return this.hasAttribute("inert"); },
            set(on) {
                if (on) this.setAttribute("inert", "");
                else this.removeAttribute("inert");
            },
        });
    }

    // Only what the lyrics map needs: call back when an element's size changes.
    if (!window.ResizeObserver) {
        window.ResizeObserver = class {
            constructor(callback) { this.callback = callback; }
            observe(el) {
                let size = "";
                setInterval(() => {
                    const now = `${el.clientWidth}x${el.clientHeight}`;
                    if (now === size) return;
                    size = now;
                    this.callback();
                }, 250);
            }
        };
    }

    // Pointer events made from touch events. A touch always reports to the element
    // it started on, so capturing only has to keep the page from scrolling.
    if (!window.PointerEvent) {
        const captured = new Set();
        Element.prototype.setPointerCapture = (id) => { captured.add(id); };
        Element.prototype.releasePointerCapture = (id) => { captured.delete(id); };

        const forward = (touchType, pointerType) => {
            document.addEventListener(touchType, (e) => {
                Array.from(e.changedTouches).forEach((touch) => {
                    const event = new Event(pointerType, { bubbles: true, cancelable: true });
                    event.pointerId = touch.identifier;
                    event.pointerType = "touch";
                    event.button = pointerType === "pointermove" ? -1 : 0;
                    event.clientX = touch.clientX;
                    event.clientY = touch.clientY;
                    touch.target.dispatchEvent(event);

                    if (pointerType === "pointermove") {
                        // Not on buttons: that could cancel the tap.
                        const onButton = touch.target.closest && touch.target.closest("button");
                        if (captured.has(touch.identifier) && !onButton && e.cancelable) e.preventDefault();
                    } else if (pointerType !== "pointerdown") {
                        captured.delete(touch.identifier);
                    }
                });
            }, { passive: false });
        };
        forward("touchstart", "pointerdown");
        forward("touchmove", "pointermove");
        forward("touchend", "pointerup");
        forward("touchcancel", "pointercancel");
    }
})();
