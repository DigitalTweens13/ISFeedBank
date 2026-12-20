// Compile-time compatibility of the wire DTOs and the fields consumed by each client.
import type * as API from '../docs/packages/contracts/typescript/src/index'
import type { Command, Profile, Route, Ticket, State } from '../src/individual/FECode/web/mobile/flow'
import type { Entry } from '../src/individual/FECode/web/src/model'
import type { Case } from '../src/individual/FECode/web/src/report'
import type { Assignment, Fragment, ReviewResult } from '../src/individual/FECode/web/W05/topics'

type Fits<Consumer, Message extends Consumer> = Message
type OwnerCommand = Profile & {role: 'product_owner'} & Omit<Command, 'caseId' | 'to_status'> & {
  to_status: Exclude<State, 'new' | 'escalated'>
}

export type ClientChecks = [
  Fits<Case, API.CaseSummary>,
  Fits<Route, API.RouteSnapshot>,
  Fits<Entry, API.PanelReview>,
  Fits<Ticket, API.CaseSummary | API.CaseDetail>,
  Fits<API.Change, OwnerCommand>,
  Fits<API.Profile, Profile>,
  Fits<Fragment, API.Fragment>,
  Fits<Assignment, API.Assignment>,
  Fits<ReviewResult, API.ReviewResult>,
  Fits<API.LabelingInput, API.ReviewsLabelingTaskV1>,
  Fits<API.CasesEventV1, API.PendingCase>,
]
