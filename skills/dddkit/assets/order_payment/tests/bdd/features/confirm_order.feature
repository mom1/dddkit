Feature: Order confirmation
  Scenario: Confirm an order with two books
    Given a draft order for two books
    When the customer confirms the order
    Then the order is confirmed

  Scenario: Reject an empty order
    Given a draft order without items
    When the customer confirms the order
    Then confirmation is refused because the order is empty
    And the order remains a draft
