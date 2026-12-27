// Small extras for one reading plan. The page works without any of this.
(() => {
    const print = document.querySelector('[data-print]');
    if (print) {
        print.hidden = false;
        print.addEventListener('click', () => window.print());
    }
    // Point out today's reading. This only looks at today's date; nothing is saved.
    const today = document.querySelector('[data-today]');
    const markToday = () => {
        const now = new Date();
        const id = date => [date.getFullYear(), date.getMonth() + 1, date.getDate()]
            .map(n => String(n).padStart(2, '0')).join('-');
        const day = document.getElementById(id(now));
        const old = document.querySelector('[aria-current="date"]');
        if (old && old !== day) old.removeAttribute('aria-current');
        if (day) day.setAttribute('aria-current', 'date');
        // A weekend on a Monday to Friday plan: offer the week just read, to catch up.
        const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (now.getDay() + 6) % 7);
        const first = document.getElementById(id(monday));
        const target = day || (first && first.closest('.plan-week'));
        today.hidden = !target;
        if (!target) return;
        const link = today.querySelector('a');
        link.href = '#' + target.id;
        link.textContent = day ? "Go to today's reading" : "Go to this week's readings";
    };
    if (today) {
        markToday();
        // A tab left open overnight moves on to the new day.
        document.addEventListener('visibilitychange', markToday);
    }
    const jump = document.querySelector('.week-jump');
    if (!jump) return;
    // Close the picker after choosing a week; open it when coming back to it.
    document.addEventListener('click', event => {
        const link = event.target.closest('a');
        if (!link) return;
        if (jump.contains(link)) jump.open = false;
        else if (link.getAttribute('href') === '#weeks') jump.open = true;
    });
})();
