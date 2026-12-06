import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const STORAGE = "studio-panel-widths-v1";
const MAX_SIDE = 640;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function loadWidths() {
    try {
        const value = JSON.parse(localStorage.getItem(STORAGE) || "{}") || {};
        return Object.fromEntries(["bin", "insp"].flatMap(side => Number.isFinite(value[side])
            && value[side] >= 0 && value[side] <= MAX_SIDE ? [[side, value[side]]] : []));
    } catch { return {}; }
}

function storeWidths(widths) {
    try { localStorage.setItem(STORAGE, JSON.stringify(widths)); } catch { /* Browser storage can be unavailable. */ }
}

function measure(grid, widths, layout) {
    const style = getComputedStyle(grid);
    const width = grid.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
        - 2 * parseFloat(style.columnGap);
    if (width <= 0) return null;
    const center = Math.min(400, Math.round(width * 0.56));
    const available = Math.floor(width - center);
    const count = Number(layout.bin) + Number(layout.insp);
    const min = count ? Math.min(170, Math.floor(available / count)) : 0;
    const sides = ["bin", "insp"];
    const target = sides.map(side => layout[side]
        ? clamp(widths[side] ?? parseFloat(style.getPropertyValue(`--${side}-w`)), min, MAX_SIDE) : 0);
    const total = target[0] + target[1];
    const stretch = total > available ? (available - min * count) / (total - min * count) : 1;
    const actual = target.map((value, index) => layout[sides[index]] ? Math.floor(min + (value - min) * stretch) : 0);
    for (let index = 0; index < sides.length; index++) {
        const variable = `--resized-${sides[index]}`;
        const value = `${actual[index]}px`;
        if (grid.style.getPropertyValue(variable) !== value) grid.style.setProperty(variable, value);
    }
    const frame = grid.querySelector(":scope > .center")?.getBoundingClientRect();
    if (!frame || frame.height <= 0) return null;
    const gap = parseFloat(style.columnGap);
    return Object.fromEntries(sides.flatMap((side, index) => {
        if (!layout[side]) return [];
        const max = Math.min(MAX_SIDE, available - actual[1 - index]);
        if (max <= min) return [];
        return [[side, {min, max, width: actual[index], top: frame.top, height: frame.height,
            left: index === 0 ? frame.left - gap / 2 : frame.right + gap / 2}]];
    }));
}

export function PanelResizers({layout, workspace}) {
    const host = useRef(null);
    const widths = useRef(null);
    const drag = useRef(null);
    const sync = useRef(null);
    const [handles, setHandles] = useState({});
    if (widths.current === null) widths.current = loadWidths();
    useLayoutEffect(() => {
        const shell = host.current.parentElement;
        let grid = null;
        const update = () => {
            const measured = grid ? measure(grid, widths.current, layout) || {} : {};
            setHandles(previous => JSON.stringify(previous) === JSON.stringify(measured) ? previous : measured);
        };
        const resize = new ResizeObserver(update);
        const attach = () => {
            const next = shell.querySelector(":scope > .studio-workspace:not([hidden]) > .work, :scope > .work");
            if (grid !== next) {
                if (grid) resize.unobserve(grid);
                grid = next;
                if (grid) resize.observe(grid);
            }
            update();
        };
        const children = new MutationObserver(attach);
        children.observe(shell, {childList: true});
        for (const wrapper of shell.querySelectorAll(":scope > .studio-workspace")) {
            children.observe(wrapper, {childList: true, attributes: true, attributeFilter: ["hidden"]});
        }
        resize.observe(shell);
        sync.current = update;
        attach();
        return () => {
            children.disconnect();
            resize.disconnect();
            sync.current = null;
            if (drag.current) storeWidths(widths.current);
            drag.current = null;
        };
    }, [workspace, layout.bin, layout.insp]);

    function size(side, width, bounds, commit = false) {
        widths.current[side] = Math.round(clamp(width, bounds.min, bounds.max));
        sync.current?.();
        if (commit) storeWidths(widths.current);
    }

    function onKey(event, side, bounds) {
        const direction = side === "bin" ? 1 : -1;
        const width = {ArrowLeft: bounds.width - 16 * direction, ArrowRight: bounds.width + 16 * direction,
            Home: bounds.min, End: bounds.max}[event.key];
        if (width === undefined) return;
        event.preventDefault();
        event.stopPropagation();
        size(side, width, bounds, true);
    }

    function stop(event) {
        if (drag.current?.id !== event.pointerId) return;
        drag.current = null;
        storeWidths(widths.current);
    }

    return html`<div class="panel-resizers" ref=${host}>
        ${Object.entries(handles).map(([side, bounds]) => html`<div key=${side}
            class="panel-resizer" data-panel-resizer=${side} role="separator" tabIndex=${0}
            aria-label=${side === "bin" ? "调整左侧面板宽度" : "调整右侧面板宽度"}
            aria-orientation="vertical" aria-valuemin=${bounds.min} aria-valuemax=${bounds.max}
            aria-valuenow=${bounds.width}
            style=${{left: bounds.left, top: bounds.top, height: bounds.height}}
            onKeyDown=${event => onKey(event, side, bounds)}
            onPointerDown=${event => {
                if (event.button !== 0 || drag.current) return;
                event.preventDefault();
                event.currentTarget.focus({preventScroll: true});
                event.currentTarget.setPointerCapture(event.pointerId);
                drag.current = {id: event.pointerId, start: event.clientX, width: bounds.width, side};
            }}
            onPointerMove=${event => {
                const active = drag.current;
                if (!active || active.id !== event.pointerId) return;
                size(active.side, active.width + (event.clientX - active.start) * (active.side === "bin" ? 1 : -1), bounds);
            }}
            onPointerUp=${stop} onPointerCancel=${stop} onLostPointerCapture=${stop} />`)}
    </div>`;
}
