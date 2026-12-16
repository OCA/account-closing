import {StockValuationReportFilters} from "@account/components/stock_valuation/filters/filters";
import {patch} from "@web/core/utils/patch";
import {render} from "@web/owl2/utils";

patch(StockValuationReportFilters.prototype, {
    get perProduct() {
        return Boolean(this.env.controller.state.perProduct);
    },

    async onPerProductClick() {
        await this.env.controller.togglePerProduct();
        render(this);
    },
});
