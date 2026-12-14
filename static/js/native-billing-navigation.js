// Navigate after the same-origin form POST has completed. No CSP relaxation.
const billingDestination = document.getElementById('native-billing-destination');
if (billingDestination) {
    const target = new URL(billingDestination.href);
    if (target.origin === 'https://ajebo-fix-billing.vercel.app' && target.pathname === '/') {
        // A normal link navigation, not a cross-origin form submission.
        window.location.replace(target.href);
    }
}
