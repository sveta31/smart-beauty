export default function ({data, setStateValue}) {
    const {storageKey, snapshot, action} = data;
    let ids = snapshot?.ids ?? [];
    let persisted = snapshot?.persisted ?? true;
    if (persisted) {
        try {
            const saved = JSON.parse(window.localStorage.getItem(storageKey) ?? "[]");
            ids = Array.isArray(saved) ? saved.filter(value => typeof value === "string") : [];
        } catch (error) {
            persisted = false;
        }
    }
    const token = action?.token ?? snapshot?.token ?? null;
    if (action && action.token !== snapshot?.token) {
        const selected = new Set(ids);
        if (action.add) selected.add(action.id);
        else selected.delete(action.id);
        ids = [...selected];
        if (persisted) {
            try {
                window.localStorage.setItem(storageKey, JSON.stringify(ids));
            } catch (error) {
                persisted = false;
            }
        }
    }
    if (snapshot?.persisted !== persisted || snapshot?.token !== token
            || JSON.stringify(ids) !== JSON.stringify(snapshot?.ids)) {
        setStateValue("basket", {ids, persisted, token});
    }
}
