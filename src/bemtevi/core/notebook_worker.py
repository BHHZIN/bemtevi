"""Private JSON-only QuickJS interpreter subprocess. No Python callbacks."""

from __future__ import annotations

import json
import os
import sys

from .notebook import (
    CPU_STEP_SECONDS,
    MAX_BATCH_ACTIONS,
    MAX_CELL_ACTIONS,
    MAX_IPC_BYTES,
    MAX_REFRESHES,
    MAX_RESULT_BYTES,
    MAX_SOURCE_BYTES,
    MAX_STATE_BYTES,
    MAX_WAIT_MS,
    MEMORY_LIMIT,
    STACK_LIMIT,
)

BOOTSTRAP = r"""
(function () {
    'use strict';
    // Capture primitives before the model can replace anything on globalThis.
    // The returned dispatch function is held only by the Python worker.
    const parse = JSON.parse, stringify = JSON.stringify;
    const apply = Reflect.apply, push = Array.prototype.push;
    const ownKeys = Reflect.ownKeys, remove = Reflect.deleteProperty;
    const freeze = Object.freeze, defineProperty = Object.defineProperty, keys = Object.keys;
    const descriptor = Object.getOwnPropertyDescriptor, create = Object.create;
    const isExtensible = Object.isExtensible, setPrototypeOf = Object.setPrototypeOf;
    const getPrototypeOf = Object.getPrototypeOf, objectPrototype = Object.prototype;
    const arrayPrototype = Array.prototype, isArray = Array.isArray, charCodeAt = String.prototype.charCodeAt;
    const hasOwn = Object.prototype.hasOwnProperty;
    const SetType = Set, has = Set.prototype.has, add = Set.prototype.add, erase = Set.prototype.delete;
    const finite = Number.isFinite, integer = Number.isInteger;
    const regexExec = RegExp.prototype.exec, keyPattern = /^[A-Za-z0-9_.+\-/]{1,40}$/;
    const GeneratorFunction = getPrototypeOf(function* () {}).constructor;
    const generatorNext = getPrototypeOf(getPrototypeOf((function* () {})())).next;
    const refreshToken = Symbol('notebook-refresh');
    const checkpointToken = Symbol('notebook-checkpoint');
    const state = create(null);
    let current = null, generator = null, actions = [], executing = false, inspecting = false;
    let planPause = null;
    let definitions = 0;
    const names = Object.create(null);

    function error(message) { throw new Error(message); }
    function expose(name, value) {
        defineProperty(globalThis, name, {value, enumerable:false, writable:false, configurable:false});
    }
    function enqueue(kind, args) {
        if (!executing || inspecting) error('UI primitives require an executing cell outside a metadata predicate');
        if (planPause !== null) error('Plan paused; inspect the current observation before further input');
        if (actions.length >= LIMITS.batch) error('Action limit: yield refresh() before another batch');
        apply(push, actions, [[kind, ...args]]);
    }
    function point(x,y) {
        if (!integer(x) || !integer(y)) error('Coordinates must be integer image pixels');
        return [x,y];
    }
    function path(points, limit) {
        if (!isArray(points) || points.length < 2 || points.length > limit) error('Invalid bounded path');
        const copy = [];
        for (let i=0; i<points.length; ++i) {
            const item = points[i];
            if (!isArray(item) || item.length !== 2) error('Path requires [x,y] points');
            apply(push, copy, [point(item[0], item[1])]);
        }
        return copy;
    }
    function mouse(kind,args) {
        if (args.length === 2) enqueue(kind, point(args[0],args[1]));
        else if (args.length === 1 && (typeof args[0] === 'string' || integer(args[0]))) enqueue(kind,args);
        else error('Click requires X,Y or a current element reference');
    }
    expose('click', (...args) => mouse('click',args));
    expose('double', (...args) => mouse('double',args));
    expose('right', (...args) => mouse('right',args));
    expose('move', (x,y) => enqueue('move',point(x,y)));
    expose('drag', (...args) => {
        if (args.length === 1) enqueue('stroke',[path(args[0],1024)]);
        else if (args.length === 4) enqueue('drag',[...point(args[0],args[1]),...point(args[2],args[3])]);
        else error('Drag requires four coordinates or a path');
    });
    expose('stroke', points => enqueue('stroke',[path(points,1024)]));
    expose('curve', points => {
        const copy = path(points,193);
        if (copy.length < 4 || (copy.length-1)%3 !== 0) error('Curve requires cubic control/end triples');
        enqueue('curve',[copy]);
    });
    expose('scroll', (x,y,dx,dy) => enqueue('scroll',[...point(x,y),dx,dy]));
    expose('type', (...args) => {
        if (args.length < 1 || args.length > 2 || typeof args[args.length-1] !== 'string') error('Type requires text and an optional element reference');
        if (args[args.length-1].length > 2000) error('Text exceeds the notebook limit');
        enqueue('type',args);
    });
    function checkedKey(key) {
        if (typeof key !== 'string' || !apply(regexExec,keyPattern,[key])) error('Invalid key');
        return key;
    }
    const press = key => enqueue('press',[checkedKey(key)]);
    expose('press',press); expose('key',press);
    // A bounded list of ordinary key actions. Validate the entire list and
    // remaining capacity before enqueuing, even if a cell catches an error.
    expose('keys', sequence => {
        if (!executing || !isArray(sequence) || !sequence.length || sequence.length > LIMITS.batch-actions.length)
            error('Invalid bounded key sequence; yield checkpoint() before another batch');
        const copy = [], length=sequence.length;
        for (let i=0; i<length; ++i) {
            const item=descriptor(sequence,i);
            if (!item || !apply(hasOwn,item,['value'])) error('Key sequences require ordinary array values');
            apply(push,copy,[checkedKey(item.value)]);
        }
        for (let i=0; i<copy.length; ++i) press(copy[i]);
    });
    expose('wait', ms => enqueue('wait',[ms]));
    expose('point', point);
    expose('center', rectOrElement => {
        const rect = isArray(rectOrElement) ? rectOrElement : rectOrElement.rect;
        if (!isArray(rect) || rect.length !== 4) error('Center requires a rectangle or element');
        return point(Math.floor((rect[0]+rect[2])/2),Math.floor((rect[1]+rect[3])/2));
    });
    expose('state',state);
    expose('ui',() => current);
    expose('refresh',() => refreshToken);
    expose('checkpoint',() => checkpointToken);
    // Flush any queued actions first. Each poll uses ordinary wait and fresh
    // observation requests, with the same host-enforced total limits. The
    // predicate sees metadata only and cannot queue hidden extra input.
    function* waitFor(predicate, options={}) {
        if (!executing || typeof predicate !== 'function' || options === null || typeof options !== 'object')
            error('waitFor requires a predicate and optional bounded attempts and intervalMs');
        const attempts = options.attempts === undefined ? 3 : options.attempts;
        const intervalMs = options.intervalMs === undefined ? 100 : options.intervalMs;
        if (!integer(attempts) || attempts < 1 || attempts > LIMITS.refreshes
                || !integer(intervalMs) || intervalMs < 0 || intervalMs > LIMITS.wait)
            error('Invalid waitFor polling limits');
        if (actions.length) yield refreshToken;
        function matches() {
            const previous = inspecting;
            inspecting = true;
            try { return !!predicate(current); }
            finally { inspecting = previous; }
        }
        if (matches()) return current;
        for (let index=0; index<attempts; ++index) {
            if (intervalMs) enqueue('wait',[intervalMs]);
            yield refreshToken;
            if (matches()) return current;
        }
        return null;
    }
    expose('waitFor',waitFor);
    // Exact semantic selectors are re-resolved against each authorized frame.
    // Count ambiguity before testing availability, including disabled matches.
    function validSelector(selector) {
        if (!selector || isArray(selector) || typeof selector !== 'object'
                || keys(selector).length !== 2 || typeof selector.role !== 'string'
                || !selector.role.length || selector.role.length > 80 || typeof selector.name !== 'string'
                || !selector.name.length || selector.name.length > 160)
            error('Control selector requires exact nonempty role and name');
        return selector;
    }
    function resolve(selector) {
        if (current.elements_complete === false) return {reason:'metadata_incomplete'};
        let match = null;
        for (let i=0; i<current.elements.length; ++i) {
            const element = current.elements[i];
            if (element.role !== selector.role || element.name !== selector.name) continue;
            if (match !== null) return {reason:'ambiguous_control'};
            match = element;
        }
        if (match === null) return {reason:'control_missing'};
        if (!match.selectable || match.password) return {reason:'control_protected'};
        if (!match.visible) return {reason:'control_not_visible'};
        if (!match.enabled) return {reason:'control_disabled'};
        return {element:match};
    }
    expose('findControl', selector => {
        const checked = validSelector(parse(checkedJson(selector,LIMITS.result,'Control selector')));
        return resolve(checked).element || null;
    });
    function planOptions(options) {
        const checked = parse(checkedJson(options,LIMITS.result,'Plan options'));
        if (!checked || isArray(checked) || typeof checked !== 'object') error('Invalid plan options');
        const names = keys(checked);
        for (let i=0; i<names.length; ++i) {
            if (names[i] !== 'attempts' && names[i] !== 'intervalMs' && names[i] !== 'retries')
                error('Unknown plan option');
        }
        const attempts = checked.attempts === undefined ? 3 : checked.attempts;
        const intervalMs = checked.intervalMs === undefined ? 100 : checked.intervalMs;
        const retries = checked.retries === undefined ? 1 : checked.retries;
        if (!integer(attempts) || attempts < 1 || attempts > LIMITS.refreshes
                || !integer(intervalMs) || intervalMs < 0 || intervalMs > LIMITS.wait
                || !integer(retries) || retries < 0 || retries > 3)
            error('Invalid plan polling or recovery limits');
        return {attempts,intervalMs,retries};
    }
    function planAction(action) {
        if (!action || isArray(action) || typeof action !== 'object' || keys(action).length !== 1)
            error('Plan action requires a single click, double, right or type');
        const kind = keys(action)[0], value = action[kind];
        if (kind === 'type') {
            if (!value || isArray(value) || typeof value !== 'object' || keys(value).length !== 2
                    || typeof value.text !== 'string' || value.text.length > 2000)
                error('Plan type requires target and text');
            return {kind,target:validSelector(value.target),text:value.text};
        }
        if (kind !== 'click' && kind !== 'double' && kind !== 'right') error('Unsupported plan action');
        if (isArray(value)) {
            if (value.length !== 2) error('Coordinate target requires X,Y');
            return {kind,coordinate:point(value[0],value[1])};
        }
        return {kind,target:validSelector(value)};
    }
    function checkedPlan(groups) {
        const checked = parse(checkedJson(groups,LIMITS.ipc,'Plan'));
        if (!isArray(checked) || !checked.length || checked.length > LIMITS.refreshes)
            error('Plan requires a bounded array of groups');
        const plan = [];
        let total = 0;
        for (let i=0; i<checked.length; ++i) {
            const group = checked[i];
            if (!group || typeof group !== 'object' || isArray(group) || !isArray(group.actions)
                    || !group.actions.length || group.actions.length > LIMITS.batch)
                error('Each plan group requires bounded actions');
            const names = keys(group);
            for (let j=0; j<names.length; ++j) {
                if (names[j] !== 'actions' && names[j] !== 'waitFor' && names[j] !== 'verify')
                    error('Unknown plan group property');
            }
            const items = [];
            for (let j=0; j<group.actions.length; ++j) apply(push,items,[planAction(group.actions[j])]);
            total += items.length;
            if (total > LIMITS.cellActions) error('Plan exceeds the cell action budget');
            apply(push,plan,[{actions:items, waitFor:group.waitFor === undefined ? null : validSelector(group.waitFor),
                verify:group.verify === undefined ? null : validSelector(group.verify)}]);
        }
        return plan;
    }
    function* awaitControl(selector, options) {
        // Incomplete metadata, ambiguity and protection cannot authorize input.
        // A missing/disabled/hidden control may become available after a transition.
        let found = resolve(selector);
        if (found.element || found.reason === 'metadata_incomplete' || found.reason === 'ambiguous_control'
                || found.reason === 'control_protected') return found;
        yield* waitFor(() => {
            const next = resolve(selector);
            return !!next.element || next.reason === 'metadata_incomplete' || next.reason === 'ambiguous_control'
                || next.reason === 'control_protected';
        }, options);
        return resolve(selector);
    }
    function* runPlan(groups, options={}) {
        if (!executing || actions.length) error('Run a plan at a clean checkpoint with no queued actions');
        if (planPause !== null) error('Plan paused; inspect the current observation before another plan');
        const plan = checkedPlan(groups), settings = planOptions(options);
        let completed = 0, cancelled = 0, replans = 0;
        function pending(group, reason, next=null) {
            if (planPause === null) {
                // Record the first pause in the private dispatch closure. Model
                // code cannot replace the receipt, resume input, or commit state
                // changes made after a plan requested inspection.
                const value = {status:'needs_observation',group,reason,next,completed,cancelled,replans};
                planPause = {value:checkedJson(value,LIMITS.result,'Plan pause'),state:null};
                planPause.state = checkedState();
            }
            return deepFreeze(parse(planPause.value));
        }
        for (let i=0; i<plan.length; ++i) {
            const group = plan[i];
            if (group.waitFor) {
                const ready = yield* awaitControl(group.waitFor,settings);
                if (!ready.element) return pending(i,ready.reason,group.waitFor);
            }
            let offset = 0, retries = 0;
            while (offset < group.actions.length) {
                const suffix = [];
                // Validate the whole suffix before queuing any input. Fresh
                // refs, never retained old IDs, authorize semantic actions.
                for (let j=offset; j<group.actions.length; ++j) {
                    const action = group.actions[j];
                    if (action.coordinate) {
                        if (retries || (i && !group.waitFor)) return pending(i,'coordinate_requires_observation');
                        const [x,y] = action.coordinate;
                        if (x < 0 || y < 0 || x >= current.width || y >= current.height)
                            return pending(i,'coordinate_out_of_bounds');
                        if (i) {
                            const ready = resolve(group.waitFor).element;
                            if (!ready || x < ready.rect[0] || y < ready.rect[1]
                                    || x >= ready.rect[2] || y >= ready.rect[3])
                                return pending(i,'coordinate_requires_observation');
                        }
                        apply(push,suffix,[[action.kind,x,y]]);
                    } else {
                        const target = resolve(action.target);
                        if (!target.element) return pending(i,target.reason,action.target);
                        const record = action.kind === 'type' ? [action.kind,target.element.id,action.text]
                            : [action.kind,target.element.id];
                        apply(push,suffix,[record]);
                    }
                }
                for (let j=0; j<suffix.length; ++j) enqueue(suffix[j][0],suffix[j].slice(1));
                const fresh = yield checkpointToken;
                const receipt = fresh.receipt;
                if (!receipt || !integer(receipt.completed) || !integer(receipt.cancelled)
                        || receipt.completed < 0 || receipt.cancelled < 0
                        || receipt.completed+receipt.cancelled !== suffix.length)
                    error('Unrecognized action receipt; inspect the current window');
                completed += receipt.completed;
                cancelled += receipt.cancelled;
                offset += receipt.completed;
                if (receipt.status === 'completed' && receipt.cancelled === 0) break;
                if (receipt.status !== 'replan' || receipt.cancelled === 0)
                    error('Action outcome is uncertain; inspect the current window');
                replans++;
                if (retries >= settings.retries) return pending(i,'recovery_limit');
                retries++;
                if (group.waitFor && !resolve(group.waitFor).element)
                    return pending(i,'transition_changed',group.waitFor);
            }
            if (group.verify) {
                const verified = yield* awaitControl(group.verify,settings);
                if (!verified.element) return pending(i,verified.reason,group.verify);
            }
        }
        return {status:'completed',groups:plan.length,completed,cancelled,replans};
    }
    expose('runPlan',runPlan);
    // Routines retain only exact selectors and verified state transitions in
    // the private interpreter closure, scoped to the lifetime of its window.
    const routines = create(null);
    let carryRoutines = false;
    function restoreTable(encoded) {
        if (typeof encoded !== 'string' || observationVersion !== 1) return;
        const table = parse(encoded), labels = keys(table);
        if (labels.length > 12) error('Invalid session routine table');
        carryRoutines = true;
        for (let i=0; i<labels.length; i++) {
            const name = routineName(labels[i]);
            routines[name] = deepFreeze(table[name]);
        }
    }
    // Imported records are data. Validate them again with the same parser
    // before an explicit invocation, including the original visual scope.
    function recheckedSteps(steps) {
        if (!isArray(steps) || !steps.length || steps.length > 6) error('Invalid saved routine');
        const input = [];
        for (let i=0; i<steps.length; i++) {
            const a = steps[i].action, v = steps[i].verify;
            const verify = v.metric ? {metric:v.metric} : {target:v.target,state:v.state};
            if (v.metric && v.min !== null) verify.min = v.min;
            if (v.metric && v.max !== null) verify.max = v.max;
            apply(push,input,[a.press ? {press:a.press,verify} : {click:a.coordinate || a.click,verify}]);
        }
        const parsed = checkedRoutine(input);
        if (checkedJson(steps,LIMITS.state,'Saved steps') !== checkedJson(parsed,LIMITS.state,'Rechecked steps'))
            return null;
        return parsed;
    }
    const routineNamePattern = /^[A-Za-z][A-Za-z0-9_-]{0,47}$/;
    let routineCalls = 0, routineActive = false, observationVersion = 0, simulated = null;
    function routineName(name) {
        if (typeof name !== 'string' || !apply(regexExec,routineNamePattern,[name]))
            error('Routine names require 1–48 ASCII letters, digits, underscores or hyphens');
        return name;
    }
    function checkedRoutine(steps) {
        const data = parse(checkedJson(steps,LIMITS.result,'Routine steps'));
        if (!isArray(data) || !data.length || data.length > 6)
            error('Routine requires 1–6 verified control actions');
        const result = [];
        for (let i=0; i<data.length; i++) {
            const step = data[i];
            if (!step || isArray(step) || typeof step !== 'object' || keys(step).length !== 2
                    || !step.verify || isArray(step.verify) || typeof step.verify !== 'object'
                    || keys(step.verify).length < 2)
                error('Each routine step requires one click or navigation key and verify');
            let verify;
            if (typeof step.verify.metric === 'string') {
                const v = step.verify, comparison = current.comparison;
                if (!apply(regexExec,/^[A-Za-z][A-Za-z0-9_]{0,63}$/,[v.metric])
                        || (v.min === undefined && v.max === undefined)
                        || keys(v).length !== 1 + (v.min === undefined ? 0 : 1) + (v.max === undefined ? 0 : 1)
                        || (v.min !== undefined && !finite(v.min)) || (v.max !== undefined && !finite(v.max))
                        || (v.min !== undefined && v.max !== undefined && v.min > v.max)
                        || !comparison || !integer(comparison.scope_id) || comparison.scope_id < 0
                        || comparison.scope_id >= 281474976710656 || v.metric === 'scope_id'
                        || !finite(comparison[v.metric]))
                    error('Visual verification requires an authorized, scoped numeric comparison');
                verify = {metric:v.metric,min:v.min === undefined ? null : v.min,
                    max:v.max === undefined ? null : v.max,scope:comparison.scope_id,request:comparison.request || null};
            } else {
                if (keys(step.verify).length !== 2) error('Invalid control verification');
                const target = validSelector(step.verify.target), state = step.verify.state;
                if (state !== 'visible' && state !== 'selected' && state !== 'unselected'
                        && state !== 'expanded' && state !== 'collapsed'
                        && state !== 'checked' && state !== 'unchecked' && state !== 'focused')
                    error('Unknown routine verification state');
                verify = {target,state};
            }
            let action;
            if (typeof step.press === 'string') {
                if (!apply(regexExec,/^(up|down|left|right|tab|shift\+tab|escape|space|home|end|pageup|pagedown|w|a|s|d)$/,[step.press]))
                    error('Routine key is outside the navigation allowlist');
                if (apply(regexExec,/^[wasd]$/,[step.press]) && !verify.metric)
                    error('Movement keys require visual verification');
                action = {press:step.press};
            } else if (isArray(step.click)) {
                if (!verify.metric || step.click.length !== 2)
                    error('Coordinate routine actions require visual verification');
                const capabilities = current.capabilities;
                const viewport = capabilities && capabilities.page_rect ? capabilities.page_rect : null;
                action = {coordinate:point(step.click[0],step.click[1]),viewport,
                    width:current.width,height:current.height};
            } else {
                action = {click:validSelector(step.click)};
            }
            apply(push,result,[{action,verify}]);
        }
        return deepFreeze(result);
    }
    // Undefined means the comparison is unsafe, not that the state is false.
    // A missing control can establish only a false precondition for visibility.
    function routineCondition(verify) {
        if (verify.metric) {
            const c = current.comparison;
            if (!c || c.scope_id !== verify.scope || !finite(c[verify.metric])) return undefined;
            return (verify.min === null || c[verify.metric] >= verify.min)
                && (verify.max === null || c[verify.metric] <= verify.max);
        }
        if (current.elements_complete !== true) return undefined;
        let found = null;
        for (let i=0; i<current.elements.length; i++) {
            const element = current.elements[i];
            if (element.role !== verify.target.role || element.name !== verify.target.name) continue;
            if (found !== null || element.password || !element.selectable) return undefined;
            found = element;
        }
        if (verify.state === 'visible') return found !== null && found.visible;
        if (found === null || !found.visible) return undefined;
        if (verify.state === 'focused') return found.focused;
        if (verify.state === 'expanded' || verify.state === 'collapsed')
            return typeof found.expanded === 'boolean' ? found.expanded === (verify.state === 'expanded') : undefined;
        if (verify.state === 'selected' || verify.state === 'unselected')
            return typeof found.selected === 'boolean' ? found.selected === (verify.state === 'selected') : undefined;
        return found.toggle_state === 0 || found.toggle_state === 1
            ? found.toggle_state === (verify.state === 'checked' ? 1 : 0) : undefined;
    }
    function routinePause(name, step, reason, completed) {
        const value = {status:'needs_observation',routine:name,step,reason,completed};
        planPause = {value:checkedJson(value,LIMITS.result,'Routine pause'),state:checkedState()};
        return deepFreeze(value);
    }
    function* performRoutine(name, steps, learning) {
        if (!executing || inspecting || actions.length || routineActive || planPause !== null)
            error('Run routines at a clean checkpoint');
        if (++routineCalls > 2) error('Routine invocation limit per cell');
        routineActive = true;
        try {
            // A fresh host observation before each invocation, even when the
            // current cell has already read a frame.
            let before = observationVersion;
            yield refreshToken;
            if (observationVersion !== before+1) error('Routine requires a fresh host observation');
            for (let i=0; i<steps.length; i++) {
                const step = steps[i];
                if (routineCondition(step.verify) !== false)
                    return routinePause(name,i,'verification_precondition_not_false',i);
                const action = step.action;
                if (action.click) {
                    if (current.elements_complete !== true)
                        return routinePause(name,i,'metadata_incomplete',i);
                    const target = resolve(action.click);
                    if (!target.element) return routinePause(name,i,target.reason,i);
                    enqueue('click',[target.element.id]);
                } else {
                    // Navigation may never type into a known password or edit
                    // control. Coordinate replay needs a verified page viewport.
                    for (let j=0;j<current.elements.length;j++) {
                        const element = current.elements[j];
                        const protectedControl = element.password || element.role === 'ComboBoxControl'
                            || element.role === 'EditControl' || element.role === 'Edit' || element.role === 'textbox';
                        if (protectedControl && element.focused)
                            return routinePause(name,i,'protected_focus',i);
                        if (action.coordinate && protectedControl && element.visible) {
                            const [x,y] = action.coordinate, rect = element.rect;
                            if (x >= rect[0] && x < rect[2] && y >= rect[1] && y < rect[3])
                                return routinePause(name,i,'protected_coordinate',i);
                        }
                    }
                    if (action.coordinate) {
                        const capabilities = current.capabilities;
                        const exclusivePage = capabilities && capabilities.transport === 'messages'
                            && capabilities.focus_mode === 'exclusive' && capabilities.page_rect
                            && capabilities.physical_pointer_independent === true;
                        if (!capabilities || (capabilities.transport !== 'cdp' && !exclusivePage)
                                || capabilities.coordinate_input === 'accessible_control_only')
                            return routinePause(name,i,'coordinate_transport_not_supported',i);
                        const viewport = capabilities.page_rect || null;
                        const [x,y] = action.coordinate;
                        if (action.width !== current.width || action.height !== current.height
                                || stringify(viewport) !== stringify(action.viewport))
                            return routinePause(name,i,'coordinate_viewport_changed',i);
                        if (viewport === null && capabilities.detached !== true)
                            return routinePause(name,i,'coordinate_viewport_missing',i);
                        const rect = viewport || [0,0,current.width,current.height];
                        if (x <= rect[0] || y <= rect[1] || x >= rect[2]-1 || y >= rect[3]-1)
                            return routinePause(name,i,'coordinate_out_of_bounds',i);
                        enqueue('click',[x,y]);
                    } else {
                        // Incomplete metadata cannot rule out a protected focus.
                        if (current.elements_complete !== true)
                            return routinePause(name,i,'metadata_incomplete',i);
                        enqueue('press',[action.press]);
                    }
                }
                before = observationVersion;
                yield checkpointToken;
                if (observationVersion !== before+1)
                    error('Routine requires a fresh host action receipt');
                const receipt = current.receipt;
                if (!receipt || receipt.status !== 'completed' || receipt.completed !== 1 || receipt.cancelled !== 0)
                    return routinePause(name,i,'action_not_confirmed',i);
                if (simulated !== false)
                    return routinePause(name,i,'action_not_delivered',i);
                if (routineCondition(step.verify) !== true)
                    return routinePause(name,i,'verification_failed',i+1);
            }
            if (learning) routines[name] = steps;
            return {status:'completed',routine:name,steps:steps.length,learned:learning};
        } finally {
            routineActive = false;
        }
    }
    expose('learnRoutine',function* (name,steps) {
        name = routineName(name);
        if (apply(hasOwn,routines,[name])) error('Forget the existing routine before learning a replacement');
        if (keys(routines).length >= 12) error('Session routine limit reached');
        return yield* performRoutine(name,checkedRoutine(steps),true);
    });
    expose('runRoutine',function* (name) {
        name = routineName(name);
        if (!apply(hasOwn,routines,[name])) error('Unknown session routine');
        const steps = carryRoutines ? recheckedSteps(routines[name]) : routines[name];
        if (!steps) return routinePause(name,0,'routine_scope_changed',0);
        return yield* performRoutine(name,steps,false);
    });
    expose('listRoutines',(details=false) => {
        const names = keys(routines);
        if (details !== true) return names;
        const result = [];
        for (let i=0; i<names.length; i++) {
            const name = names[i], steps = routines[name];
            let comparison = null;
            for (let j=0; j<steps.length; j++) {
                if (steps[j].verify.request) comparison = steps[j].verify.request;
            }
            apply(push,result,[{name,steps:steps.length,comparison}]);
        }
        return result;
    });
    expose('forgetRoutine',name => {
        if (!executing || inspecting || routineActive || planPause !== null) error('Cannot forget a routine now');
        name = routineName(name);
        if (!apply(hasOwn,routines,[name])) return false;
        return remove(routines,name);
    });

    expose('selectThen',function* (selection,destination,options={}) {
        const selected = parse(checkedJson(selection,LIMITS.ipc,'Selection'));
        if (!isArray(selected) || !selected.length || selected.length > LIMITS.batch)
            error('Selection requires a bounded list of exact control selectors or coordinates');
        const actions = [];
        for (let i=0; i<selected.length; ++i) apply(push,actions,[{click:selected[i]}]);
        return yield* runPlan([{actions},{waitFor:destination,actions:[{click:destination}]}],options);
    });
    expose('define',(name,fn) => {
        if (planPause !== null) error('Plan paused; inspect the current observation before defining helpers');
        if (!executing || typeof name !== 'string' || !/^[A-Za-z_$][A-Za-z0-9_$]{0,63}$/.test(name)
            || typeof fn !== 'function' || name.startsWith('__')) error('Invalid persistent helper definition');
        const known = apply(hasOwn,names,[name]);
        if (!known && (definitions >= 32 || name in globalThis)) error('Persistent helper limit or reserved name');
        if (!known) { names[name] = true; definitions++; }
        defineProperty(globalThis,name,{value:fn,writable:false,configurable:true,enumerable:false});
        return fn;
    });
    // JSON serialization must never inherit a user-installed toJSON hook.
    // Proxies can hide properties behind ownKeys/descriptor traps; the notebook
    // does not need them, and descriptor validation must remain side-effect free.
    freeze(objectPrototype);
    freeze(arrayPrototype);
    expose('Proxy',undefined);
    // Bare QuickJS exposes no node/DOM/OS API. Explicitly seal common host
    // capability names; no Python add_callable or module/bytecode loader exists.
    for (const name of ['require','process','fetch','XMLHttpRequest','WebSocket','document','window','navigator','Deno','Bun','std','os','console']) {
        if (!(name in globalThis)) expose(name,undefined);
    }
    function deepFreeze(value, depth=0) {
        if (depth>12) error('Observation is too deep');
        if (value !== null && typeof value === 'object') {
            for (const key of keys(value)) deepFreeze(value[key],depth+1);
            freeze(value);
        }
        return value;
    }
    function checkedJson(value, limit, label) {
        let nodes = 0;
        const ancestors = new SetType();
        function dataProperty(item, key) {
            const property = descriptor(item,key);
            // JSON.stringify invokes own toJSON methods before a replacer and
            // silently skips symbols/nonenumerable props. Inspect actual own
            // descriptors first, without reading accessor-backed properties.
            if (typeof key !== 'string' || key === 'toJSON' || !property || !property.enumerable
                || !apply(hasOwn,property,['value'])) error(label+' contains a non-JSON property');
            return property.value;
        }
        function clone(item, depth=0) {
            if (++nodes > 20000 || depth > 32) error(label+' structure limit reached');
            const type = typeof item;
            if (item === null || type === 'boolean' || type === 'string' || (type === 'number' && finite(item))) {
                if (type === 'string' && item.length > limit) error(label+' size limit reached');
                return item;
            }
            if (type !== 'object') error(label+' must contain JSON data only');
            const proto = getPrototypeOf(item), array = isArray(item);
            if (array ? proto !== arrayPrototype && proto !== null : proto !== null && proto !== objectPrototype) {
                error(label+' must contain plain JSON objects');
            }
            if (apply(has,ancestors,[item])) error(label+' contains a cycle');
            apply(add,ancestors,[item]);
            const properties = ownKeys(item);
            if (properties.length > 20000 - nodes) error(label+' property limit reached');
            let output;
            if (array) {
                const length = descriptor(item,'length').value;
                if (!integer(length) || length < 0 || length > 20000 - nodes) error(label+' array limit reached');
                output = [];
                // A sparse JSON array represents absent entries as null. Its
                // own length is the only permitted nonenumerable property.
                for (let i=0;i<properties.length;++i) {
                    const key=properties[i];
                    if (key === 'length') continue;
                    if (typeof key !== 'string' || !/^(0|[1-9][0-9]*)$/.test(key) || +key >= length) {
                        error(label+' contains a non-JSON array property');
                    }
                    dataProperty(item,key);
                }
                setPrototypeOf(output,null);
                for (let i=0;i<length;++i) {
                    const key=''+i;
                    const child=descriptor(item,key) ? clone(dataProperty(item,key),depth+1) : clone(null,depth+1);
                    defineProperty(output,key,{value:child,enumerable:true,writable:true,configurable:true});
                }
            } else {
                output = create(null);
                for (let i=0;i<properties.length;++i) {
                    const key=properties[i];
                    const child=clone(dataProperty(item,key),depth+1);
                    defineProperty(output,key,{value:child,enumerable:true,writable:true,configurable:true});
                }
            }
            apply(erase,ancestors,[item]);
            return output;
        }
        const text = stringify(clone(value));
        if (typeof text !== 'string' || text.length > limit) error(label+' size limit reached');
        let bytes = 0;
        for (let i=0; i<text.length; ++i) {
            const code = apply(charCodeAt,text,[i]);
            if (code < 0x80) bytes++;
            else if (code < 0x800) bytes += 2;
            else if (code >= 0xd800 && code <= 0xdbff && i+1<text.length) { bytes += 4; i++; }
            else bytes += 3;
            if (bytes>limit) error(label+' size limit reached');
        }
        return text;
    }

    function checkedState() {
        // The root is always a mutable JSON object so its identity stays
        // stable for helper functions. Commit canonical JSON only after a cell
        // completes, preserving aliases during that cell's checkpoints.
        if (getPrototypeOf(state) !== null || !isExtensible(state)) error('Notebook state root must remain a mutable JSON object');
        const properties = ownKeys(state);
        for (let i=0;i<properties.length;++i) {
            if (!descriptor(state,properties[i]).configurable) error('Notebook state properties must remain configurable');
        }
        return checkedJson(state,LIMITS.state,'Notebook state');
    }

    function commitState(text) {
        // Canonicalize the actual stored graph, rather than only measuring a
        // possibly misleading serialized projection. This also strips hidden
        // exotic internal state from any object with a disguised prototype.
        const value=parse(text), old=ownKeys(state), fresh=ownKeys(value);
        for (let i=0;i<old.length;++i) if (!remove(state,old[i])) error('Could not commit notebook state');
        for (let i=0;i<fresh.length;++i) {
            const key=fresh[i];
            defineProperty(state,key,{value:descriptor(value,key).value,enumerable:true,writable:true,configurable:true});
        }
    }
    return function dispatch(op, source, observationJson, sessionTable) {
        observationVersion++;
        // Keep the existing public checkpoint receipt shape. Only the
        // trusted routine code consumes the host's simulation flag.
        const observation = parse(observationJson);
        simulated = observation.receipt ? observation.receipt.simulated : null;
        if (observation.receipt) remove(observation.receipt,'simulated');
        current = deepFreeze(observation);
        actions = [];
        let step;
        if (op === 'start') {
            if (generator !== null) error('Previous notebook cell is still running');
            planPause = null;
            restoreTable(sessionTable);
            routineCalls = 0;
            routineActive = false;
            generator = new GeneratorFunction('"use strict";\n'+source)();
        } else if (op !== 'resume' || generator === null) {
            error('No paused notebook cell');
        }
        executing = true;
        try { step = apply(generatorNext,generator,[current]); }
        catch (exc) { if (planPause === null) throw exc; }
        finally { executing = false; }
        if (planPause !== null) {
            // A pause terminates the whole cell even if source ignored the
            // result, caught the input denial, threw, or yielded again.
            // Snapshot serialization occurred before returning to model code.
            generator = null;
            if (planPause.state === null) error('Could not preserve state at plan pause');
            commitState(planPause.state);
            return '{"kind":"completed","actions":[],"value":'+planPause.value+'}';
        }
        const stateJson = checkedState();
        const actionJson = checkedJson(actions,LIMITS.ipc,'Notebook actions');
        if (!step.done) {
            if (step.value !== refreshToken && step.value !== checkpointToken)
                error('Only yield refresh() or checkpoint() may suspend a notebook cell');
            return '{"kind":"checkpoint","recover":'+(step.value === checkpointToken ? 'true' : 'false')+',"actions":'+actionJson+'}';
        }
        generator = null;
        const value = step.value === undefined ? 'null' : checkedJson(step.value,LIMITS.result,'Notebook result');
        commitState(stateJson);
        const table = carryRoutines ? ',"routineTable":'+checkedJson(routines,LIMITS.state,'Saved routines') : '';
        return '{"kind":"completed","actions":'+actionJson+',"value":'+value+table+'}';
    };
})()
"""


def _resource_limits() -> None:
    if os.name == "nt":
        return  # the parent assigns a kill-on-close Windows Job before sending code
    import resource

    try:
        ceiling = 256 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
    except (OSError, ValueError):
        pass  # QuickJS still enforces its independent heap and stack limits


def _send(response: dict) -> None:
    blob = (json.dumps(response, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")
    if len(blob) > MAX_IPC_BYTES:
        raise ValueError("Notebook response exceeded the IPC limit.")
    sys.stdout.buffer.write(blob)
    sys.stdout.buffer.flush()


def main():
    try:
        _resource_limits()
        import quickjs

        context = quickjs.Context()
        context.set_memory_limit(MEMORY_LIMIT)
        context.set_max_stack_size(STACK_LIMIT)
        context.set_time_limit(CPU_STEP_SECONDS)
        limits = json.dumps({"batch": MAX_BATCH_ACTIONS, "cellActions": MAX_CELL_ACTIONS, "state": MAX_STATE_BYTES, "result": MAX_RESULT_BYTES,
                             "ipc": MAX_IPC_BYTES, "refreshes": MAX_REFRESHES, "wait": MAX_WAIT_MS})
        # The limits live in the private dispatch closure, not a mutable JS global.
        bridge = context.eval("(function(LIMITS){return " + BOOTSTRAP.strip() + ";})(Object.freeze(" + limits + "))")
        _send({"kind": "ready", "pid": os.getpid()})
        while True:
            raw = sys.stdin.buffer.readline(MAX_IPC_BYTES + 1)
            if not raw:
                return 0
            if len(raw) > MAX_IPC_BYTES or not raw.endswith(b"\n"):
                raise ValueError("Notebook request exceeded its IPC limit.")
            request = json.loads(raw)
            op = request.get("op")
            source = request.get("source", "")
            if (op not in {"start", "resume"} or not isinstance(source, str)
                    or len(source.encode("utf-8")) > MAX_SOURCE_BYTES or not isinstance(request.get("observation"), dict)):
                raise ValueError("Invalid notebook request.")
            table = request.get("routineTable")
            result = bridge(op, source, json.dumps(request["observation"], ensure_ascii=True, separators=(",", ":")),
                            json.dumps(table, ensure_ascii=True, separators=(",", ":")) if isinstance(table, dict) else None)
            if not isinstance(result, str) or len(result.encode("utf-8")) > MAX_IPC_BYTES:
                raise ValueError("Notebook interpreter returned an oversized or invalid response.")
            response = json.loads(result)
            if not isinstance(response, dict):
                raise ValueError("Notebook interpreter returned a malformed response.")
            _send(response)
    except Exception as exc:
        # No tracebacks, local paths, environment values or internal code leave
        # the child. QuickJS exceptions can include user-provided source text;
        # only expose the first bounded error line to the host.
        message = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        try:
            _send({"kind": "error", "detail": "Notebook interpreter: " + message})
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
